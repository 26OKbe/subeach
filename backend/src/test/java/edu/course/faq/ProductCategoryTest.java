package edu.course.faq;

import static org.assertj.core.api.Assertions.*;

import com.fasterxml.jackson.databind.ObjectMapper;
import edu.course.faq.product.ProductCatalog;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;
import java.util.Map;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.springframework.web.server.ResponseStatusException;

class ProductCategoryTest {
  @TempDir Path dir;
  private final ObjectMapper mapper = new ObjectMapper();

  @Test
  void categoryAppliesBeforePagingAndKeywordRanking() throws Exception {
    Path data = dir.resolve("catalog.jsonl");
    var items = List.of("a", "b", "c");
    var rows = new java.util.ArrayList<String>();
    for (var id : items)
      rows.add(
          mapper.writeValueAsString(
              Map.of(
                  "id",
                  id,
                  "title",
                  "cotton storage bag " + id,
                  "sourceDataset",
                  "test",
                  "datasetRevision",
                  "fixture")));
    Files.write(data, rows);
    Path categories = dir.resolve("product-categories.json");
    var mapping =
        Map.of(
            "version",
            1,
            "categories",
            List.of(Map.of("id", "home"), Map.of("id", "bags")),
            "items",
            Map.of("a", "bags", "b", "home", "c", "bags"));
    Files.writeString(categories, mapper.writeValueAsString(mapping));
    try (var catalog = new ProductCatalog(mapper, data.toString())) {
      var page = catalog.search("", 1, 1, "bags");
      assertThat(page.total()).isEqualTo(2);
      assertThat(page.catalogTotal()).isEqualTo(3);
      assertThat(page.items()).extracting(ProductCatalog.Product::id).containsExactly("c");
      assertThat(catalog.search("cotton", 0, 12, "home").items())
          .extracting(ProductCatalog.Product::id)
          .containsExactly("b");
      assertThat(catalog.search("notebook", 0, 12, "home").total()).isZero();
      assertThat(catalog.search("cotton", 0, 12).total()).isEqualTo(3);
      assertThatThrownBy(() -> catalog.search("", 0, 1, "unknown"))
          .isInstanceOfSatisfying(
              ResponseStatusException.class,
              e -> assertThat(e.getStatusCode().value()).isEqualTo(400));
    }
    // A catalogue with a stale category sidecar must never present a partial filter as complete.
    Files.writeString(
        categories,
        mapper.writeValueAsString(
            Map.of(
                "version",
                1,
                "categories",
                List.of(Map.of("id", "home")),
                "items",
                Map.of("a", "home"))));
    try (var catalog = new ProductCatalog(mapper, data.toString())) {
      assertThatThrownBy(() -> catalog.search("", 0, 12))
          .isInstanceOfSatisfying(
              ResponseStatusException.class,
              e -> assertThat(e.getStatusCode().value()).isEqualTo(503));
    }
  }
}
