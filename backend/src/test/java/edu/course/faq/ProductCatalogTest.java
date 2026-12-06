package edu.course.faq;

import static org.assertj.core.api.Assertions.*;

import com.fasterxml.jackson.databind.ObjectMapper;
import edu.course.faq.api.ExperimentCollections;
import edu.course.faq.api.ExperimentService;
import edu.course.faq.product.ProductCatalog;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.Map;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.springframework.web.server.ResponseStatusException;

class ProductCatalogTest {
  @TempDir Path temporary;
  private final ObjectMapper mapper = new ObjectMapper();

  @Test
  void missingCatalogIsNotFabricated() throws Exception {
    try (var catalog = new ProductCatalog(mapper, temporary.resolve("missing.jsonl").toString())) {
      assertThat(catalog.search("coffee", 0, 12).catalogTotal()).isZero();
      assertThatThrownBy(() -> catalog.find("not-real"))
          .isInstanceOf(ResponseStatusException.class);
    }
  }

  @Test
  void productLookupPreservesProvenanceAndFiltersUnsafeLinks() throws Exception {
    Path file = temporary.resolve("products.jsonl");
    var one =
        Map.of(
            "id",
            "us:test-coffee",
            "title",
            "Coffee filter stainless steel",
            "brand",
            "Test Fixture",
            "description",
            "Washable filter fixture",
            "locale",
            "us",
            "sourceDataset",
            "synthetic-unit-test",
            "datasetRevision",
            "test-v1",
            "sourceUrl",
            "javascript:alert(1)");
    var two =
        Map.of(
            "id",
            "us:test-mouse",
            "title",
            "Wireless computer mouse",
            "brand",
            "Test Fixture",
            "description",
            "Input device fixture",
            "locale",
            "us",
            "sourceDataset",
            "synthetic-unit-test",
            "datasetRevision",
            "test-v1");
    Files.writeString(file, mapper.writeValueAsString(one) + "\n" + mapper.writeValueAsString(two));
    try (var catalog = new ProductCatalog(mapper, file.toString())) {
      var result = catalog.search("coffee filter", 0, 12);
      assertThat(result.total()).isEqualTo(1);
      assertThat(result.items().getFirst().id()).isEqualTo("us:test-coffee");
      assertThat(result.items().getFirst().sourceDataset()).isEqualTo("synthetic-unit-test");
      assertThat(result.items().getFirst().sourceUrl()).isEmpty();
      assertThat(catalog.search("", 1, 1).items().getFirst().id()).isEqualTo("us:test-mouse");
    }
  }

  @Test
  void catalogWithoutProvenanceFailsClosed() throws Exception {
    Path file = temporary.resolve("invalid.jsonl");
    Files.writeString(file, "{\"id\":\"x\",\"title\":\"Unattributed product\"}");
    try (var catalog = new ProductCatalog(mapper, file.toString())) {
      assertThatThrownBy(() -> catalog.search("", 0, 12))
          .isInstanceOf(ResponseStatusException.class);
    }
  }

  @Test
  void experimentCollectionsStaySeparateAndRejectPathTraversal() throws Exception {
    var original =
        new ExperimentService(
            mapper,
            temporary.resolve("missing.json").toString(),
            temporary.resolve("latency.json").toString());
    var service = new ExperimentCollections(mapper, original, temporary.toString());
    Files.writeString(
        temporary.resolve("product-v1.json"),
        "{\"status\":\"development-complete\",\"stage\":\"product-search-development\",\"dataset\":{\"name\":\"Product fixture\",\"queryCount\":10},\"runs\":[],\"notice\":\"Unit test, not experimental results\"}");
    var result = mapper.valueToTree(service.get("product-v1"));
    assertThat(result.path("dataset").path("queryCount").asInt()).isEqualTo(10);
    assertThat(mapper.valueToTree(service.get("webfaq-probe")).path("status").asText())
        .isEqualTo("not-run");
    assertThatThrownBy(() -> service.get("../outside")).isInstanceOf(ResponseStatusException.class);
  }
}
