package edu.course.faq;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.Mockito.*;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import edu.course.faq.product.ProductCatalog;
import java.util.Map;
import java.util.Optional;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.autoconfigure.web.servlet.AutoConfigureMockMvc;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.mock.web.MockHttpSession;
import org.springframework.test.context.bean.override.mockito.MockitoBean;
import org.springframework.test.web.servlet.MockMvc;

@SpringBootTest(properties = "faq.worker-url=http://127.0.0.1:1")
@AutoConfigureMockMvc
class ProductChatTest {
  @Autowired MockMvc mvc;
  @Autowired ObjectMapper mapper;
  @MockitoBean ProductCatalog catalog;

  private final ProductCatalog.Product fixture =
      new ProductCatalog.Product(
          "us:test",
          "Fixture camera adapter for Sony A6500",
          "Fixture",
          "",
          "us",
          "",
          "Test catalog",
          "test-revision",
          "fixture",
          Map.of("color", "Red", "bulletPoints", "Designed for Sony A6500"));

  private JsonNode send(MockHttpSession session, Map<String, String> body) throws Exception {
    var reply =
        mvc.perform(
                post("/api/v1/chat")
                    .session(session)
                    .contentType("application/json")
                    .content(mapper.writeValueAsString(body)))
            .andExpect(status().isOk())
            .andReturn();
    return mapper.readTree(reply.getResponse().getContentAsByteArray());
  }

  @Test
  void lookupUsesSelectedRowWithProvenanceAndReportsMissingLiveData() throws Exception {
    when(catalog.find("us:test")).thenReturn(fixture);
    var session = new MockHttpSession();
    var facts = send(session, Map.of("message", "是什么品牌、什么颜色？", "productId", "us:test"));
    assertThat(facts.path("answer").asText()).contains("Fixture", "红色", "Red");
    assertThat(facts.path("modelVersion").asText()).isEqualTo("catalog-fields-v1");
    assertThat(facts.path("knowledgeVersion").asText()).isEqualTo("test-revision");
    JsonNode source = facts.path("sources").get(0);
    assertThat(source.path("sourceType").asText()).isEqualTo("product");
    assertThat(source.path("faqId").asText()).isEqualTo("us:test");
    var live = send(session, Map.of("message", "还有货吗，多少钱", "productId", "us:test"));
    assertThat(live.path("answer").asText()).contains("不含实时价格或库存");
    var fit = send(session, Map.of("message", "兼容 A650 吗？", "productId", "us:test"));
    assertThat(fit.path("answer").asText()).contains("无法确认 A650", "A6500");
  }

  @Test
  void uniquelyMentionedProductUsesCatalogAndUnselectedContextDoesNotLeak() throws Exception {
    String question = "Fixture A6500 是什么颜色？";
    when(catalog.mentionedIn(question)).thenReturn(Optional.of(fixture));
    var session = new MockHttpSession();
    var identified = send(session, Map.of("message", question));
    assertThat(identified.path("sources").get(0).path("faqId").asText()).isEqualTo("us:test");
    var reset = send(session, Map.of("message", "什么颜色？"));
    assertThat(reset.path("modelVersion").asText()).isNotEqualTo("catalog-fields-v1");
  }

  @Test
  void selectedProductDoesNotOverrideRefundClarificationOrItsFollowup() throws Exception {
    var session = new MockHttpSession();
    var refund = send(session, Map.of("message", "我的退款什么时候到账", "productId", "us:test"));
    assertThat(refund.path("action").asText()).isEqualTo("clarify");
    var followup =
        send(
            session,
            Map.of(
                "message",
                "已提交退款申请",
                "optionId",
                "requested",
                "clarificationId",
                refund.path("clarificationId").asText(),
                "productId",
                "us:test"));
    assertThat(followup.path("sources").get(0).path("faqId").asText()).isEqualTo("refund-status");
    verifyNoInteractions(catalog);
  }

  @Test
  void malformedProductIdIsRejected() throws Exception {
    mvc.perform(
            post("/api/v1/chat")
                .contentType("application/json")
                .content(mapper.writeValueAsString(Map.of("message", "品牌？", "productId", "../x"))))
        .andExpect(status().isBadRequest());
  }

  @Test
  void clearConnectionsAndBottleCountsAreAnsweredInChineseFromTheSelectedTitle() throws Exception {
    var session = new MockHttpSession();
    when(catalog.find("us:test"))
        .thenReturn(item("Fixture Wired Earbuds", ""))
        .thenReturn(item("Wireless Mouse, USB receiver", ""))
        .thenReturn(item("Example Drink Bottle, 16.9 Fl Oz, 6 Count", ""));
    var wired = send(session, Map.of("message", "是有线还是无线？", "productId", "us:test"));
    assertThat(wired.path("answer").asText()).contains("有线连接");
    var wireless = send(session, Map.of("message", "是无线鼠标吗，支持蓝牙吗？", "productId", "us:test"));
    assertThat(wireless.path("answer").asText()).contains("无线连接", "无法确认蓝牙");
    var pack = send(session, Map.of("message", "一组有几瓶，每瓶多大？", "productId", "us:test"));
    assertThat(pack.path("answer").asText()).contains("每组 6 瓶", "每瓶 16.9 液量盎司");
  }

  @Test
  void compatibilityPreservesNegationAndLooksBeyondTheBeginningOfAPassage() throws Exception {
    var session = new MockHttpSession();
    when(catalog.find("us:test"))
        .thenReturn(
            item(
                "Fixture remote",
                "Designed for Sony A6500. "
                    + "Additional product facts. ".repeat(12)
                    + "Not compatible with A650."));
    var fit = send(session, Map.of("message", "兼容 A650 和 A6500 吗？", "productId", "us:test"));
    assertThat(fit.path("answer").asText())
        .contains("Not compatible with A650", "Sony A6500")
        .doesNotContain("无法确认");
  }

  private ProductCatalog.Product item(String title, String points) {
    return new ProductCatalog.Product(
        "us:test",
        title,
        "",
        "",
        "us",
        "",
        "Fixture data",
        "test-r1",
        "",
        Map.of("bulletPoints", points));
  }
}
