package edu.course.faq;

import static org.assertj.core.api.Assertions.assertThat;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import java.util.Map;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.autoconfigure.web.servlet.AutoConfigureMockMvc;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.mock.web.MockHttpSession;
import org.springframework.test.web.servlet.MockMvc;

@SpringBootTest(properties = "faq.worker-url=http://127.0.0.1:1")
@AutoConfigureMockMvc
class ChatIntegrationTest {
  @Autowired MockMvc mvc;
  @Autowired ObjectMapper mapper;

  JsonNode send(MockHttpSession session, Map<String, String> body) throws Exception {
    var result =
        mvc.perform(
                post("/api/v1/chat")
                    .session(session)
                    .contentType("application/json")
                    .content(mapper.writeValueAsString(body)))
            .andExpect(status().isOk())
            .andReturn();
    return mapper.readTree(
        result.getResponse().getContentAsString(java.nio.charset.StandardCharsets.UTF_8));
  }

  @Test
  void shippingHasEvidence() throws Exception {
    var response = send(new MockHttpSession(), Map.of("message", "下单后什么时候发货"));
    assertThat(response.path("action").asText()).isEqualTo("answer");
    assertThat(response.path("sources").get(0).path("faqId").asText()).isEqualTo("shipping-time");
  }

  @Test
  void refundClarificationUsesOnlyOwnSession() throws Exception {
    var session = new MockHttpSession();
    var question = send(session, Map.of("message", "我的退款什么时候到账"));
    assertThat(question.path("action").asText()).isEqualTo("clarify");
    var clarification = question.path("clarificationId").asText();
    var answer =
        send(
            session,
            Map.of(
                "message", "已提交退款申请", "clarificationId", clarification, "optionId", "requested"));
    assertThat(answer.path("sources").get(0).path("faqId").asText()).isEqualTo("refund-status");
    mvc.perform(
            post("/api/v1/chat")
                .session(new MockHttpSession())
                .contentType("application/json")
                .content(
                    mapper.writeValueAsString(
                        Map.of(
                            "message",
                            "已提交",
                            "clarificationId",
                            clarification,
                            "optionId",
                            "requested"))))
        .andExpect(status().isConflict());
  }

  @Test
  void unknownQuestionIsRefused() throws Exception {
    var response = send(new MockHttpSession(), Map.of("message", "解释量子纠缠的数学原理"));
    assertThat(response.path("action").asText()).isEqualTo("refuse");
    assertThat(response.path("sources").isEmpty()).isTrue();
  }

  @Test
  void unavailableModelCannotPretendToAnswer() throws Exception {
    mvc.perform(
            post("/api/v1/chat")
                .contentType("application/json")
                .content("{\"message\":\"发货\",\"modelId\":\"qwen-lora\"}"))
        .andExpect(status().isUnprocessableEntity());
  }

  @Test
  void blankInputIsRejected() throws Exception {
    mvc.perform(
            post("/api/v1/chat").contentType("application/json").content("{\"message\":\"  \"}"))
        .andExpect(status().isBadRequest());
  }
}
