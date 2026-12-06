package edu.course.faq.chat;

import edu.course.faq.knowledge.FaqEntry;
import edu.course.faq.knowledge.FaqRepository;
import edu.course.faq.retrieval.Bm25Retriever;
import edu.course.faq.retrieval.ModelGateway;
import jakarta.servlet.http.HttpSession;
import java.util.ArrayList;
import java.util.HashSet;
import java.util.List;
import java.util.NoSuchElementException;
import java.util.UUID;
import java.util.concurrent.TimeUnit;
import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;
import org.springframework.web.server.ResponseStatusException;

@Service
public class ChatService {
  private static final String PENDING = "refund-clarification";
  private static final String PENDING_MODEL = "refund-model";
  private final Bm25Retriever retriever;
  private final FaqRepository repository;
  private final ModelGateway models;

  /** Each comparison receives its own state; it never reads or writes a servlet session. */
  private static class Conversation {
    final String id;
    String pending;
    String pendingModel;

    Conversation(String id, String pending, String pendingModel) {
      this.id = id;
      this.pending = pending;
      this.pendingModel = pendingModel;
    }
  }

  public ChatService(Bm25Retriever retriever, FaqRepository repository, ModelGateway models) {
    this.retriever = retriever;
    this.repository = repository;
    this.models = models;
  }

  public ChatResponse reply(ChatRequest request, HttpSession session) throws Exception {
    synchronized (session) {
      if (request.sessionId() != null && !request.sessionId().equals(session.getId())) {
        throw new ResponseStatusException(HttpStatus.CONFLICT, "会话已失效，请开始新会话");
      }
      long start = System.nanoTime();
      var context =
          new Conversation(
              session.getId(),
              (String) session.getAttribute(PENDING),
              (String) session.getAttribute(PENDING_MODEL));
      ChatResponse response = reply(request, context, models.select(request.modelId()), start);
      // Commit pending state only after a successful reply; a worker failure preserves the
      // conversation.
      session.setAttribute(PENDING, context.pending);
      session.setAttribute(PENDING_MODEL, context.pendingModel);
      return response;
    }
  }

  public CompareResponse compare(CompareRequest request) {
    if (new HashSet<>(request.modelIds()).size() != request.modelIds().size()) {
      throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "对照模型不能重复");
    }
    var listing =
        request.modelIds().stream().allMatch("bm25"::equals)
            ? List.of(ModelGateway.BM25)
            : models.listing();
    var results = new ArrayList<CompareResponse.Item>();
    for (String id : request.modelIds()) {
      String label =
          listing.stream()
              .filter(model -> model.id().equals(id))
              .map(ModelGateway.ModelInfo::label)
              .findFirst()
              .orElse(id);
      try {
        var model = models.selectFrom(id, listing);
        var context = new Conversation("compare-" + UUID.randomUUID(), null, null);
        var input = new ChatRequest(request.message(), null, null, null, id);
        ChatResponse response = reply(input, context, model, System.nanoTime());
        results.add(new CompareResponse.Item(id, label, "ok", response, null));
      } catch (ResponseStatusException failure) {
        results.add(new CompareResponse.Item(id, label, "error", null, failure.getReason()));
      } catch (Exception failure) {
        results.add(new CompareResponse.Item(id, label, "error", null, "该模型本次对照失败，请稍后重试"));
      }
    }
    return new CompareResponse(List.copyOf(results), "seed-v1", "同题对照，非正式benchmark");
  }

  private ChatResponse reply(
      ChatRequest request, Conversation context, ModelGateway.ModelInfo model, long start)
      throws Exception {
    if (request.clarificationId() != null) {
      if (!request.clarificationId().equals(context.pending)
          || !model.id().equals(context.pendingModel)) {
        throw new ResponseStatusException(HttpStatus.CONFLICT, "追问已失效或模型已切换，请重新描述问题");
      }
      String faqId =
          switch (request.optionId() == null ? "" : request.optionId()) {
            case "requested" -> "refund-status";
            case "not-requested" -> "refund-apply";
            default -> throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "请选择有效的退款状态");
          };
      context.pending = null;
      context.pendingModel = null;
      return answer(repository.findById(faqId), context, model, start);
    }
    if (request.optionId() != null) {
      throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "缺少追问标识");
    }
    context.pending = null;
    context.pendingModel = null;
    String message = request.message().strip();
    if (message.contains("人工")) {
      return result(
          context,
          model,
          "handoff",
          "当前是课程演示商店，尚未接入真实人工客服。实际购物请通过订单所在商家的官方客服入口联系。",
          List.of(),
          null,
          List.of(),
          start);
    }
    var lexicalHits = retriever.search(message, 5);
    FaqEntry best = null;
    if (model.id().equals("bm25")) {
      if (!lexicalHits.isEmpty()) best = lexicalHits.getFirst().faq();
    } else {
      var neural = models.retrieve(model, message);
      model =
          new ModelGateway.ModelInfo(
              model.id(),
              model.label(),
              model.status(),
              neural.modelVersion(),
              model.stage(),
              false);
      for (var hit : neural.hits()) {
        try {
          FaqEntry faq = repository.findById(hit.faqId());
          if (best == null) best = faq;
        } catch (NoSuchElementException error) {
          throw new ResponseStatusException(HttpStatus.BAD_GATEWAY, "模型索引与当前知识库不一致");
        }
      }
    }
    // Shared development guard only. It is not learned calibration or a probability.
    if (best == null || lexicalHits.isEmpty() || lexicalHits.getFirst().score() < 1.0f) {
      return result(
          context,
          model,
          "refuse",
          "目前的演示知识库没有足够依据回答这个问题。你可以咨询订单、物流、退换货、支付或发票。",
          List.of(),
          null,
          List.of(),
          start);
    }
    if (best.id().equals("refund-status")
        && !message.contains("已退款")
        && !message.contains("已提交")
        && !message.contains("审核通过")) {
      context.pending = UUID.randomUUID().toString();
      context.pendingModel = model.id();
      return result(
          context,
          model,
          "clarify",
          "我先确认一下：你目前是否已经提交退款申请？",
          List.of(),
          context.pending,
          List.of(
              new ChatResponse.Option("not-requested", "还没有申请"),
              new ChatResponse.Option("requested", "已提交退款申请")),
          start);
    }
    return answer(best, context, model, start);
  }

  private ChatResponse answer(
      FaqEntry faq, Conversation context, ModelGateway.ModelInfo model, long start) {
    var source =
        new ChatResponse.Source(
            faq.id(), faq.title(), faq.sourceLabel(), faq.sourceType(), faq.version());
    return result(context, model, "answer", faq.answer(), List.of(source), null, List.of(), start);
  }

  private ChatResponse result(
      Conversation context,
      ModelGateway.ModelInfo model,
      String action,
      String text,
      List<ChatResponse.Source> sources,
      String clarification,
      List<ChatResponse.Option> options,
      long start) {
    return new ChatResponse(
        UUID.randomUUID().toString(),
        context.id,
        action,
        text,
        sources,
        model.modelVersion(),
        "seed-v1",
        TimeUnit.NANOSECONDS.toMillis(System.nanoTime() - start),
        clarification,
        options,
        model.stage());
  }
}
