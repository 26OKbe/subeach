package edu.course.faq.product;

import static org.assertj.core.api.Assertions.assertThat;

import java.util.List;
import java.util.Map;
import org.junit.jupiter.api.Test;

class ProductMentionsTest {
  private ProductCatalog.Product entry(String id, String title) {
    return new ProductCatalog.Product(id, title, "", "", "us", "", "test", "v1", "", Map.of());
  }

  @Test
  void resolvesOnlyCompleteAndDistinctCatalogueIdentities() {
    var earphones = entry("us:B003ELYQJI", "Panasonic ErgoFit Wired Earbuds, RP-HJE120-R");
    var adapter = entry("us:B079T2CM5V", "Replacement cable for RP-HJE120-R, Red");
    var index = new ProductMentions(List.of(earphones, adapter));
    for (var question : List.of("松下 RP‑HJE120‑R 耳机什么颜色？", "us:B003ELYQJI 的颜色", "b003elyqji是什么品牌")) {
      assertThat(index.resolve(question)).contains(earphones.id());
    }
    for (var question :
        List.of("jp:B003ELYQJI", "RP-HJE120-RX", "两件有什么不同 US:B003ELYQJI 和 US:B079T2CM5V", "red")) {
      assertThat(index.resolve(question)).isEmpty();
    }
    assertThat(new ProductMentions(List.of(adapter)).resolve("RP-HJE120-R有什么颜色")).isEmpty();
    var duplicateModel = entry("us:B000000002", "RP-HJE120-R Blue");
    assertThat(new ProductMentions(List.of(earphones, duplicateModel)).resolve("RP-HJE120-R颜色"))
        .isEmpty();
  }
}
