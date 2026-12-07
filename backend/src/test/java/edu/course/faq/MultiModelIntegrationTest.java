package edu.course.faq;

import static org.assertj.core.api.Assertions.assertThat;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpServer;
import edu.course.faq.retrieval.ModelGateway;
import java.io.IOException;
import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;
import java.util.Map;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import org.junit.jupiter.api.AfterAll;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.autoconfigure.web.servlet.AutoConfigureMockMvc;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.mock.web.MockHttpSession;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;
import org.springframework.test.web.servlet.MockMvc;

@SpringBootTest
@AutoConfigureMockMvc
class MultiModelIntegrationTest {
  static final String SCRATCH = "scratch-modern-webfaq-probe-s42";
  static final String FROZEN = "bge-frozen-webfaq-probe-s42";
  static final String TRAINED_LAST = "scratch-modern-trained-last-s42";
  static final ObjectMapper JSON = new ObjectMapper();
  static final ExecutorService EXECUTOR = Executors.newVirtualThreadPerTaskExecutor();
  static final HttpServer WORKER;
  static final Path AGGREGATE;
  static final Path LATENCY;
  static volatile String mode = "ready";
  static volatile String serviceRoute = "invoice";

  static {
    try {
      AGGREGATE = Files.createTempDirectory("faq-experiments-test-").resolve("latest.json");
      LATENCY = AGGREGATE.resolveSibling("online-latency.json");
      WORKER = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
      WORKER.setExecutor(EXECUTOR);
      WORKER.createContext(
          "/models",
          exchange -> {
            if (mode.equals("offline")) {
              respond(exchange, 503, Map.of("message", "unavailable"));
              return;
            }
            respond(
                exchange,
                200,
                Map.of(
                    "items",
                    mode.equals("service")
                        ? List.of(model(ModelGateway.SERVICE_INTENT_MODEL))
                        : List.of(model(SCRATCH), model(FROZEN), model(TRAINED_LAST))));
          });
      WORKER.createContext(
          "/retrieve",
          exchange -> {
            if (mode.equals("failure")) {
              respond(exchange, 500, Map.of("message", "model failure"));
              return;
            }
            if (mode.equals("slow")) {
              try {
                Thread.sleep(500);
              } catch (InterruptedException error) {
                Thread.currentThread().interrupt();
              }
            }
            var request = JSON.readTree(exchange.getRequestBody());
            if (mode.equals("service")) {
              respond(
                  exchange,
                  200,
                  Map.of(
                      "modelId",
                      ModelGateway.SERVICE_INTENT_MODEL,
                      "modelVersion",
                      "stub-probe-v1",
                      "stage",
                      "service-intent-supervised",
                      "hits",
                      List.of(),
                      "route",
                      Map.of("label", serviceRoute, "score", 1.8, "margin", 0.5)));
              return;
            }
            String faqId =
                request.path("message").asText().contains("退款") ? "refund-status" : "shipping-time";
            if (mode.equals("bad-index")) faqId = "missing-faq-id";
            respond(
                exchange,
                200,
                Map.of(
                    "modelId",
                    request.path("modelId").asText(),
                    "modelVersion",
                    "stub-probe-v1",
                    "stage",
                    mode.equals("expanded") ? "webfaq-expanded-development" : "general-faq-probe",
                    "calibrated",
                    false,
                    "hits",
                    List.of(Map.of("faqId", faqId, "score", 0.42))));
          });
      WORKER.start();
    } catch (IOException error) {
      throw new ExceptionInInitializerError(error);
    }
  }

  static Map<String, Object> model(String id) {
    return Map.of(
        "id",
        id,
        "label",
        "Test probe",
        "status",
        "ready",
        "modelVersion",
        "stub-probe-v1",
        "stage",
        mode.equals("service")
            ? "service-intent-supervised"
            : mode.equals("expanded") ? "webfaq-expanded-development" : "general-faq-probe",
        "calibrated",
        false);
  }

  static void respond(HttpExchange exchange, int status, Object body) throws IOException {
    byte[] bytes = JSON.writeValueAsBytes(body);
    exchange.getResponseHeaders().add("Content-Type", "application/json");
    try {
      exchange.sendResponseHeaders(status, bytes.length);
      exchange.getResponseBody().write(bytes);
    } finally {
      exchange.close();
    }
  }

  @DynamicPropertySource
  static void properties(DynamicPropertyRegistry registry) {
    registry.add("faq.worker-url", () -> "http://127.0.0.1:" + WORKER.getAddress().getPort());
    registry.add("faq.worker-timeout-ms", () -> "150");
    registry.add("faq.worker-listing-timeout-ms", () -> "300");
    registry.add("faq.experiments-path", () -> AGGREGATE.toString());
    registry.add("faq.online-latency-path", () -> LATENCY.toString());
  }

  @Autowired MockMvc mvc;
  @Autowired ObjectMapper mapper;

  @BeforeEach
  void reset() throws IOException {
    mode = "ready";
    Files.deleteIfExists(AGGREGATE);
    Files.deleteIfExists(LATENCY);
  }

  @AfterAll
  static void close() throws IOException {
    WORKER.stop(0);
    EXECUTOR.shutdownNow();
    Files.deleteIfExists(AGGREGATE);
    Files.deleteIfExists(LATENCY);
    Files.deleteIfExists(AGGREGATE.getParent());
  }

  JsonNode postJson(String path, MockHttpSession session, Object body) throws Exception {
    var result =
        mvc.perform(
                post(path)
                    .session(session)
                    .contentType("application/json")
                    .content(mapper.writeValueAsString(body)))
            .andExpect(status().isOk())
            .andReturn();
    return mapper.readTree(result.getResponse().getContentAsString(StandardCharsets.UTF_8));
  }

  @Test
  void supervisedRouterUsesPolicySourceAndRespectsTheUsersAddressPreference() throws Exception {
    mode = "service";
    serviceRoute = "invoice";
    var session = new MockHttpSession();
    var response =
        postJson(
            "/api/v1/chat",
            session,
            Map.of("message", "劳烦帮我查一下票据，想请您用敬称", "modelId", ModelGateway.SERVICE_INTENT_MODEL));
    assertThat(response.path("sources").get(0).path("faqId").asText()).isEqualTo("invoice");
    assertThat(response.path("answer").asText()).contains("您", "发票申请入口");
    serviceRoute = "refund-clarify";
    var pending =
        postJson(
            "/api/v1/chat",
            session,
            Map.of("message", "我想问售后的进度", "modelId", ModelGateway.SERVICE_INTENT_MODEL));
    var next =
        postJson(
            "/api/v1/chat",
            session,
            Map.of(
                "message",
                "已经申请了",
                "modelId",
                ModelGateway.SERVICE_INTENT_MODEL,
                "clarificationId",
                pending.path("clarificationId").asText(),
                "optionId",
                "requested"));
    assertThat(next.path("sources").get(0).path("faqId").asText()).isEqualTo("refund-status");
  }

  @Test
  void supervisedRouterAnswersSocialTurnsAndRejectsUnknownPolicyIds() throws Exception {
    mode = "service";
    serviceRoute = "thanks";
    var message = Map.of("message", "多谢帮忙！", "modelId", ModelGateway.SERVICE_INTENT_MODEL);
    var result = postJson("/api/v1/chat", new MockHttpSession(), message);
    assertThat(result.path("sources").isEmpty()).isTrue();
    assertThat(result.path("answer").asText()).contains("不客气");
    serviceRoute = "unknown-policy";
    mvc.perform(
            post("/api/v1/chat")
                .contentType("application/json")
                .content(mapper.writeValueAsString(message)))
        .andExpect(status().isBadGateway());
  }

  @Test
  void expandedFaqModelKeepsItsDevelopmentStage() throws Exception {
    mode = "expanded";
    var response =
        postJson(
            "/api/v1/chat",
            new MockHttpSession(),
            Map.of("message", "下单后什么时候发货", "modelId", SCRATCH));
    assertThat(response.path("stage").asText())
        .isEqualTo("webfaq-expanded-development-bm25-guard-uncalibrated");
    assertThat(response.path("modelVersion").asText()).isEqualTo("stub-probe-v1");
  }

  @Test
  void selectedNeuralModelReturnsItsActualVersionAndSource() throws Exception {
    var response =
        postJson(
            "/api/v1/chat",
            new MockHttpSession(),
            Map.of("message", "下单后什么时候发货", "modelId", SCRATCH));
    assertThat(response.path("modelVersion").asText()).isEqualTo("stub-probe-v1");
    assertThat(response.path("stage").asText()).contains("guard-uncalibrated");
    assertThat(response.path("sources").get(0).path("faqId").asText()).isEqualTo("shipping-time");
  }

  @Test
  void additionalWorkerModelAndItsTruthfulLabelAreExposed() throws Exception {
    var result = mvc.perform(get("/api/v1/models")).andExpect(status().isOk()).andReturn();
    var items =
        mapper
            .readTree(result.getResponse().getContentAsString(StandardCharsets.UTF_8))
            .path("items");
    JsonNode additional = null;
    for (var item : items) if (TRAINED_LAST.equals(item.path("id").asText())) additional = item;
    assertThat(additional).isNotNull();
    assertThat(additional.path("label").asText()).isEqualTo("Test probe");
    assertThat(additional.path("status").asText()).isEqualTo("ready");
    var answer =
        postJson(
            "/api/v1/chat",
            new MockHttpSession(),
            Map.of("message", "下单后什么时候发货", "modelId", TRAINED_LAST));
    assertThat(answer.path("modelVersion").asText()).isEqualTo("stub-probe-v1");
  }

  @Test
  void listingDistinguishesOfflineWorkerFromAvailableBm25() throws Exception {
    mode = "offline";
    var result = mvc.perform(get("/api/v1/models")).andExpect(status().isOk()).andReturn();
    var items =
        mapper
            .readTree(result.getResponse().getContentAsString(StandardCharsets.UTF_8))
            .path("items");
    for (var item : items) {
      assertThat(item.path("status").asText())
          .isEqualTo(item.path("id").asText().equals("bm25") ? "ready" : "unavailable");
    }
    mvc.perform(
            post("/api/v1/chat")
                .contentType("application/json")
                .content(mapper.writeValueAsString(Map.of("message", "发货", "modelId", SCRATCH))))
        .andExpect(status().isServiceUnavailable());
    var baseline = postJson("/api/v1/chat", new MockHttpSession(), Map.of("message", "下单后什么时候发货"));
    assertThat(baseline.path("modelVersion").asText()).isEqualTo("lucene-bm25-0.1");
  }

  @Test
  void workerFailureProducesErrorCardWithoutBm25Fallback() throws Exception {
    mode = "failure";
    mvc.perform(
            post("/api/v1/chat")
                .contentType("application/json")
                .content(mapper.writeValueAsString(Map.of("message", "发货", "modelId", SCRATCH))))
        .andExpect(status().isServiceUnavailable());
    var compare =
        postJson(
            "/api/v1/compare",
            new MockHttpSession(),
            Map.of("message", "下单后什么时候发货", "modelIds", List.of("bm25", SCRATCH)));
    assertThat(compare.path("items").get(0).path("status").asText()).isEqualTo("ok");
    assertThat(compare.path("items").get(1).path("status").asText()).isEqualTo("error");
    assertThat(compare.path("items").get(1).has("response")).isFalse();
  }

  @Test
  void comparisonDoesNotChangeChatClarificationOrShareContext() throws Exception {
    var session = new MockHttpSession();
    var pending = postJson("/api/v1/chat", session, Map.of("message", "我的退款什么时候到账"));
    var comparison =
        postJson(
            "/api/v1/compare",
            session,
            Map.of("message", "我的退款什么时候到账", "modelIds", List.of("bm25", SCRATCH, FROZEN)));
    var contexts = new java.util.HashSet<String>();
    for (var item : comparison.path("items")) {
      assertThat(item.path("status").asText()).isEqualTo("ok");
      assertThat(item.path("response").path("action").asText()).isEqualTo("clarify");
      assertThat(item.path("response").path("sessionId").asText()).startsWith("compare-");
      contexts.add(item.path("response").path("sessionId").asText());
    }
    assertThat(contexts).hasSize(3);
    String comparisonId =
        comparison.path("items").get(0).path("response").path("clarificationId").asText();
    mvc.perform(
            post("/api/v1/chat")
                .session(session)
                .contentType("application/json")
                .content(
                    mapper.writeValueAsString(
                        Map.of(
                            "message",
                            "已提交",
                            "clarificationId",
                            comparisonId,
                            "optionId",
                            "requested"))))
        .andExpect(status().isConflict());
    var answer =
        postJson(
            "/api/v1/chat",
            session,
            Map.of(
                "message",
                "已提交",
                "clarificationId",
                pending.path("clarificationId").asText(),
                "optionId",
                "requested"));
    assertThat(answer.path("sources").get(0).path("faqId").asText()).isEqualTo("refund-status");
  }

  @Test
  void batchInputRejectsEmptyDuplicateOversizedAndBlankModels() throws Exception {
    for (var modelIds :
        List.of(
            List.of(), List.of("bm25", "bm25"), List.of(""), List.of("a", "b", "c", "d", "e"))) {
      mvc.perform(
              post("/api/v1/compare")
                  .contentType("application/json")
                  .content(
                      mapper.writeValueAsString(Map.of("message", "发货", "modelIds", modelIds))))
          .andExpect(status().isBadRequest());
    }
  }

  @Test
  void workerTimeoutIsBoundedAndInvalidIndexIsNotAnAnswer() throws Exception {
    mode = "slow";
    mvc.perform(
            post("/api/v1/chat")
                .contentType("application/json")
                .content(mapper.writeValueAsString(Map.of("message", "发货", "modelId", SCRATCH))))
        .andExpect(status().isGatewayTimeout());
    mode = "bad-index";
    mvc.perform(
            post("/api/v1/chat")
                .contentType("application/json")
                .content(mapper.writeValueAsString(Map.of("message", "发货", "modelId", SCRATCH))))
        .andExpect(status().isBadGateway());
  }

  @Test
  void localAggregateIsReadWithoutRenamingOfflineMethods() throws Exception {
    var empty = mvc.perform(get("/api/v1/experiments")).andExpect(status().isOk()).andReturn();
    assertThat(
            mapper
                .readTree(empty.getResponse().getContentAsString(StandardCharsets.UTF_8))
                .path("status")
                .asText())
        .isEqualTo("not-run");
    Files.writeString(
        AGGREGATE,
        mapper.writeValueAsString(
            Map.of(
                "status",
                "probe-complete",
                "stage",
                "general-faq-probe",
                "dataset",
                Map.of("name", "test-fixture", "split", "development"),
                "runs",
                List.of(Map.of("modelId", "bm25-character-offline", "label", "离线字符BM25测试夹具")),
                "notice",
                "仅开发集探针，非电商最终测试")));
    var ready = mvc.perform(get("/api/v1/experiments")).andExpect(status().isOk()).andReturn();
    assertThat(
            mapper
                .readTree(ready.getResponse().getContentAsString(StandardCharsets.UTF_8))
                .path("runs")
                .get(0)
                .path("modelId")
                .asText())
        .isEqualTo("bm25-character-offline");
    Files.writeString(AGGREGATE, "unfinished-json");
    var invalid = mvc.perform(get("/api/v1/experiments")).andExpect(status().isOk()).andReturn();
    assertThat(
            mapper
                .readTree(invalid.getResponse().getContentAsString(StandardCharsets.UTF_8))
                .path("status")
                .asText())
        .isEqualTo("unavailable");
  }

  @Test
  void modelMetadataSeparatesLoadedProbesFromFormalDomainTraining() throws Exception {
    var result = mvc.perform(get("/api/v1/models")).andExpect(status().isOk()).andReturn();
    var payload = mapper.readTree(result.getResponse().getContentAsString(StandardCharsets.UTF_8));
    assertThat(payload.path("neuralModelsLoaded").asInt()).isEqualTo(3);
    assertThat(payload.path("formalDomainTrainingCompleted").asBoolean(true)).isFalse();
    assertThat(payload.has("neuralTrainingCompleted")).isFalse();
    mode = "offline";
    var offline = mvc.perform(get("/api/v1/models")).andExpect(status().isOk()).andReturn();
    assertThat(
            mapper
                .readTree(offline.getResponse().getContentAsString(StandardCharsets.UTF_8))
                .path("neuralModelsLoaded")
                .asInt())
        .isZero();
  }

  @Test
  void localLatencyReportHasAnIndependentMissingAndCompletedState() throws Exception {
    var missing =
        mvc.perform(get("/api/v1/benchmarks/latency")).andExpect(status().isOk()).andReturn();
    assertThat(
            mapper
                .readTree(missing.getResponse().getContentAsString(StandardCharsets.UTF_8))
                .path("status")
                .asText())
        .isEqualTo("not-run");
    Files.writeString(
        LATENCY,
        mapper.writeValueAsString(
            Map.of(
                "status",
                "completed-with-errors",
                "stage",
                "local-online-latency",
                "benchmark",
                Map.of("device", "cpu", "measuredPerModel", 500),
                "runs",
                List.of(),
                "notice",
                "本地测量测试夹具，非云端性能")));
    var completed =
        mvc.perform(get("/api/v1/benchmarks/latency")).andExpect(status().isOk()).andReturn();
    assertThat(
            mapper
                .readTree(completed.getResponse().getContentAsString(StandardCharsets.UTF_8))
                .path("status")
                .asText())
        .isEqualTo("completed-with-errors");
    var offline = mvc.perform(get("/api/v1/experiments")).andExpect(status().isOk()).andReturn();
    assertThat(
            mapper
                .readTree(offline.getResponse().getContentAsString(StandardCharsets.UTF_8))
                .path("status")
                .asText())
        .isEqualTo("not-run");
    Files.writeString(LATENCY, "{incomplete");
    var invalid =
        mvc.perform(get("/api/v1/benchmarks/latency")).andExpect(status().isOk()).andReturn();
    assertThat(
            mapper
                .readTree(invalid.getResponse().getContentAsString(StandardCharsets.UTF_8))
                .path("status")
                .asText())
        .isEqualTo("unavailable");
  }
}
