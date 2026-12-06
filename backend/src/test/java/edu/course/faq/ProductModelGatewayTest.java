package edu.course.faq;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatCode;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpServer;
import edu.course.faq.product.ProductCatalog;
import edu.course.faq.product.ProductController;
import edu.course.faq.product.ProductModelGateway;
import java.io.IOException;
import java.net.InetSocketAddress;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.concurrent.atomic.AtomicReference;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;
import org.springframework.web.server.ResponseStatusException;

/** Contract tests use an explicit worker fixture; no trained-model scores are fabricated. */
class ProductModelGatewayTest {
  private static final String MODEL = "bge-product-test-fixture";
  private static final String VERSION = "test-fixture-v1";
  private static final String STAGE = "product-search-esci-us";
  private final ObjectMapper mapper = new ObjectMapper();
  private final AtomicReference<JsonNode> received = new AtomicReference<>();
  private final AtomicInteger redirectRequests = new AtomicInteger();
  @TempDir Path temporary;
  private HttpServer worker;
  private ExecutorService executor;
  private ProductModelGateway gateway;
  private volatile int listingStatus;
  private volatile int retrievalStatus;
  private volatile List<Map<String, Object>> advertised;
  private volatile Map<String, Object> retrieval;

  @BeforeEach
  void startWorkerFixture() throws IOException {
    listingStatus = 200;
    retrievalStatus = 200;
    advertised = List.of(entry(MODEL, STAGE, "ready"));
    retrieval = result(List.of(hit("us:second", 0.8), hit("us:first", 0.7)));
    worker = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
    executor = Executors.newVirtualThreadPerTaskExecutor();
    worker.setExecutor(executor);
    worker.createContext(
        "/models", exchange -> respond(exchange, listingStatus, Map.of("items", advertised)));
    worker.createContext(
        "/retrieve",
        exchange -> {
          received.set(mapper.readTree(exchange.getRequestBody()));
          if (retrievalStatus == 302)
            exchange.getResponseHeaders().set("Location", origin() + "/redirect-target");
          respond(exchange, retrievalStatus, retrieval);
        });
    worker.createContext(
        "/redirect-target",
        exchange -> {
          redirectRequests.incrementAndGet();
          respond(exchange, 200, retrieval);
        });
    worker.start();
    gateway = new ProductModelGateway(mapper, origin());
  }

  @AfterEach
  void closeWorkerFixture() {
    if (worker != null) worker.stop(0);
    if (executor != null) executor.shutdownNow();
  }

  @ParameterizedTest
  @ValueSource(
      strings = {
        "https://127.0.0.1:8092",
        "http://192.0.2.1:8092",
        "http://localhost.example:8092",
        "http://127.0.0.1.example:8092",
        "http://user:password@127.0.0.1:8092",
        "http://127.0.0.1:8092/private",
        "http://127.0.0.1:8092/?route=external",
        "http://127.0.0.1:8092/#fragment"
      })
  void rejectsNonLoopbackOrNonOriginWorkerAddresses(String url) {
    assertThatThrownBy(() -> new ProductModelGateway(mapper, url))
        .isInstanceOf(IllegalArgumentException.class);
  }

  @ParameterizedTest
  @ValueSource(strings = {"http://127.0.0.1:8092", "http://localhost:8092/", "http://[::1]:8092/"})
  void acceptsExplicitHttpLoopbackOrigins(String url) {
    assertThatCode(() -> new ProductModelGateway(mapper, url)).doesNotThrowAnyException();
  }

  @Test
  void listingExcludesFaqUnreadyMalformedAndDuplicateModels() {
    advertised =
        List.of(
            entry("faq-model", "general-faq-probe", "ready"),
            entry("loading-product", STAGE, "loading"),
            entry("../invalid", STAGE, "ready"),
            entry(MODEL, STAGE, "ready"),
            entry(MODEL, STAGE, "ready"));
    assertThat(gateway.listing())
        .extracting(ProductModelGateway.Model::id)
        .containsExactly("bm25-product", MODEL);
    assertStatus(() -> gateway.select("faq-model"), 422);
  }

  @Test
  void rejectedListingEntryCannotShadowAReadyProductModel() {
    advertised = List.of(entry(MODEL, "general-faq-probe", "ready"), entry(MODEL, STAGE, "ready"));
    assertThat(gateway.listing())
        .extracting(ProductModelGateway.Model::id)
        .containsExactly("bm25-product", MODEL);
  }

  @Test
  void unavailableWorkerAdvertisesOnlyTheActualLocalBaseline() {
    listingStatus = 503;
    assertThat(gateway.listing()).containsExactly(ProductModelGateway.BM25);
    assertStatus(() -> gateway.select(MODEL), 422);
    assertThat(gateway.select("bm25-product")).isEqualTo(ProductModelGateway.BM25);
  }

  @Test
  void selectedModelPreservesWorkerRankingAndForwardsItsIdentity() throws IOException {
    try (var catalog = fixtureCatalog()) {
      var controller = new ProductController(catalog, gateway);
      var result = controller.search("coffee filter", MODEL, 0, 2);
      assertThat(result.items())
          .extracting(ProductCatalog.Product::id)
          .containsExactly("us:second", "us:first");
      assertThat(result.modelId()).isEqualTo(MODEL);
      assertThat(result.modelVersion()).isEqualTo(VERSION);
      assertThat(result.resultKind()).isEqualTo("ranked-candidates");
      assertThat(result.catalogTotal()).isEqualTo(2);
      assertThat(received.get().path("modelId").asText()).isEqualTo(MODEL);
      assertThat(received.get().path("message").asText()).isEqualTo("coffee filter");
      assertThat(received.get().path("topK").asInt()).isEqualTo(2);
    }
  }

  @Test
  void failedSelectedWorkerDoesNotFallBackToSuccessfulBm25Results() throws IOException {
    try (var catalog = fixtureCatalog()) {
      assertThat(catalog.search("coffee", 0, 2).items()).isNotEmpty();
      retrievalStatus = 500;
      var controller = new ProductController(catalog, gateway);
      assertStatus(() -> controller.search("coffee", MODEL, 0, 2), 503);
    }
  }

  @Test
  void doesNotFollowWorkerRedirects() {
    retrievalStatus = 302;
    var model = gateway.select(MODEL);
    assertStatus(() -> gateway.retrieve(model, "coffee", 2), 503);
    assertThat(redirectRequests).hasValue(0);
  }

  @ParameterizedTest
  @ValueSource(strings = {"modelId", "modelVersion", "stage"})
  void rejectsWrongModelVersionOrNonProductResultStage(String field) {
    var response = new HashMap<>(retrieval);
    response.put(field, field.equals("stage") ? "general-faq-probe" : "unexpected-value");
    retrieval = response;
    var model = gateway.select(MODEL);
    assertStatus(() -> gateway.retrieve(model, "coffee", 2), 502);
  }

  @Test
  void rejectsRepeatedResultIdsInsteadOfDuplicatingProducts() {
    retrieval = result(List.of(hit("us:first", 0.8), hit("us:first", 0.7)));
    var model = gateway.select(MODEL);
    assertStatus(() -> gateway.retrieve(model, "coffee", 2), 502);
  }

  @ParameterizedTest
  @ValueSource(strings = {"", "../private", "us:<bad>", "us:has space"})
  void rejectsMalformedResultIds(String id) {
    retrieval = result(List.of(hit(id, 0.8)));
    var model = gateway.select(MODEL);
    assertStatus(() -> gateway.retrieve(model, "coffee", 2), 502);
  }

  @Test
  void rejectsMoreResultsThanRequested() {
    var model = gateway.select(MODEL);
    assertStatus(() -> gateway.retrieve(model, "coffee", 1), 502);
  }

  @Test
  void rejectsMissingAndNonNumericScores() {
    var model = gateway.select(MODEL);
    for (var hit :
        List.of(Map.of("faqId", "us:first"), Map.of("faqId", "us:first", "score", "NaN"))) {
      retrieval = result(List.of(hit));
      assertStatus(() -> gateway.retrieve(model, "coffee", 2), 502);
    }
  }

  @Test
  void validShapedIdOutsideTheCatalogIsAnUpstreamFailure() throws IOException {
    retrieval = result(List.of(hit("us:missing-product", 0.8)));
    try (var catalog = fixtureCatalog()) {
      var controller = new ProductController(catalog, gateway);
      assertStatus(() -> controller.search("coffee", MODEL, 0, 2), 502);
    }
  }

  private ProductCatalog fixtureCatalog() throws IOException {
    var lines = new ArrayList<String>();
    for (String id : List.of("us:first", "us:second")) {
      lines.add(
          mapper.writeValueAsString(
              Map.of(
                  "id",
                  id,
                  "title",
                  "Coffee filter fixture " + id,
                  "retrievalText",
                  "Coffee filter fixture for gateway tests",
                  "sourceDataset",
                  "test-fixture",
                  "datasetRevision",
                  VERSION)));
    }
    Path path = temporary.resolve("product-fixtures.jsonl");
    Files.write(path, lines);
    return new ProductCatalog(mapper, path.toString());
  }

  private String origin() {
    return "http://127.0.0.1:" + worker.getAddress().getPort();
  }

  private static Map<String, Object> entry(String id, String stage, String status) {
    return Map.of(
        "id",
        id,
        "label",
        "Product worker test fixture",
        "status",
        status,
        "stage",
        stage,
        "modelVersion",
        VERSION);
  }

  private static Map<String, Object> hit(String id, double score) {
    return Map.of("faqId", id, "score", score);
  }

  private static Map<String, Object> result(List<? extends Map<String, ?>> hits) {
    return Map.of("modelId", MODEL, "modelVersion", VERSION, "stage", STAGE, "hits", hits);
  }

  private static void assertStatus(Runnable action, int expected) {
    assertThatThrownBy(action::run)
        .isInstanceOfSatisfying(
            ResponseStatusException.class,
            error -> assertThat(error.getStatusCode().value()).isEqualTo(expected));
  }

  private void respond(HttpExchange exchange, int status, Object body) throws IOException {
    byte[] bytes = mapper.writeValueAsBytes(body);
    exchange.getResponseHeaders().set("Content-Type", "application/json");
    try {
      exchange.sendResponseHeaders(status, bytes.length);
      exchange.getResponseBody().write(bytes);
    } finally {
      exchange.close();
    }
  }
}
