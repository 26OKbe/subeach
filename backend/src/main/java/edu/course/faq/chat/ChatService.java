package edu.course.faq.chat;

import edu.course.faq.knowledge.FaqEntry;
import edu.course.faq.knowledge.FaqRepository;
import edu.course.faq.product.ProductCatalog;
import edu.course.faq.retrieval.Bm25Retriever;
import edu.course.faq.retrieval.ModelGateway;
import jakarta.servlet.http.HttpSession;
import java.util.ArrayList;
import java.util.HashSet;
import java.util.List;
import java.util.NoSuchElementException;
import java.util.UUID;
import java.util.concurrent.TimeUnit;
import java.util.regex.Pattern;
import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;
import org.springframework.web.server.ResponseStatusException;

@Service
public class ChatService {
  private static final String PENDING = "refund-clarification";
  private static final String PENDING_MODEL = "refund-model";
  private static final Pattern DISTRESS =
      Pattern.compile("着急|焦急|急死|急坏|急用|很急|担心|担忧|焦虑|害怕|委屈|生气|气愤|烦躁|急需|很烦|糟心|失望|火大|久等|等了好久|等了好多天");
  private static final Pattern FORMAL = Pattern.compile("您|劳驾|烦请|敬请|劳烦|麻烦|请问|请教|打扰|请指教|请指点|有劳|可否");
  private final Bm25Retriever retriever;
  private final FaqRepository repository;
  private final ModelGateway models;
  private final ProductCatalog catalog;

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

  public ChatService(
      Bm25Retriever retriever,
      FaqRepository repository,
      ModelGateway models,
      ProductCatalog catalog) {
    this.retriever = retriever;
    this.repository = repository;
    this.models = models;
    this.catalog = catalog;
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
      ChatResponse response =
          reply(request, context, models.select(request.modelId()), start, true);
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
        var input = new ChatRequest(request.message(), null, null, null, id, null);
        ChatResponse response = reply(input, context, model, System.nanoTime(), false);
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
      ChatRequest request,
      Conversation context,
      ModelGateway.ModelInfo model,
      long start,
      boolean allowProducts)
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
      var faq = repository.findById(faqId);
      return answer(
          faq,
          context,
          model,
          start,
          ModelGateway.SERVICE_INTENT_MODEL.equals(model.id())
              ? courteous(request.message(), faq.answer())
              : faq.answer());
    }
    if (request.optionId() != null) {
      throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "缺少追问标识");
    }
    context.pending = null;
    context.pendingModel = null;
    String message = request.message().strip();
    // Product facts do not take part in FAQ model comparisons or change refund follow-ups.
    if (allowProducts && !ProductQuestions.isStoreQuestion(message)) {
      ProductCatalog.Product product = null;
      if (request.productId() != null) product = catalog.find(request.productId());
      else if (ProductQuestions.isProductQuestion(message))
        product = catalog.mentionedIn(message).orElse(null);
      if (product != null) {
        var source =
            new ChatResponse.Source(
                product.id(),
                product.title(),
                product.sourceDataset(),
                "product",
                product.datasetRevision());
        return new ChatResponse(
            UUID.randomUUID().toString(),
            context.id,
            "answer",
            courteous(message, ProductQuestions.answer(product, message)),
            List.of(source),
            "catalog-fields-v1",
            product.datasetRevision(),
            TimeUnit.NANOSECONDS.toMillis(System.nanoTime() - start),
            null,
            List.of(),
            "商品资料");
      }
    }
    if (ModelGateway.SERVICE_INTENT_MODEL.equals(model.id())) {
      var retrieval = models.retrieve(model, message);
      return routedReply(retrieval.routeLabel(), message, context, model, start);
    }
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
      return clarifyRefund(context, model, start, "我先确认一下：你目前是否已经提交退款申请？");
    }
    return answer(best, context, model, start, best.answer());
  }

  private ChatResponse routedReply(
      String route,
      String message,
      Conversation context,
      ModelGateway.ModelInfo model,
      long start) {
    return switch (route) {
      case "refund-clarify" ->
          clarifyRefund(context, model, start, courteous(message, "请问您已经提交退款申请了吗？"));
      case "greeting" ->
          result(context, model, "answer", "您好，请问有什么可以帮您？", List.of(), null, List.of(), start);
      case "thanks" ->
          result(context, model, "answer", "不客气，有需要可以随时再问。", List.of(), null, List.of(), start);
      case "handoff" ->
          result(
              context,
              model,
              "handoff",
              courteous(message, "请从订单所在商家的官方客服入口联系人工客服。本演示提供渠道指引。"),
              List.of(),
              null,
              List.of(),
              start);
      case "out-of-scope" ->
          result(
              context,
              model,
              "refuse",
              courteous(message, "现有商店政策无法核实这项请求。您可以咨询订单、配送、售后、支付或发票。"),
              List.of(),
              null,
              List.of(),
              start);
      default -> {
        FaqEntry faq;
        try {
          faq = repository.findById(route);
        } catch (NoSuchElementException error) {
          throw new ResponseStatusException(HttpStatus.BAD_GATEWAY, "意图模型与当前知识库不一致");
        }
        yield answer(faq, context, model, start, courteous(message, faq.answer()));
      }
    };
  }

  private static String courteous(String message, String body) {
    if (DISTRESS.matcher(message).find()) return "理解您的心情。" + body;
    if (FORMAL.matcher(message).find() && !body.contains("您")) return "您好。" + body;
    return body;
  }

  private ChatResponse clarifyRefund(
      Conversation context, ModelGateway.ModelInfo model, long start, String question) {
    context.pending = UUID.randomUUID().toString();
    context.pendingModel = model.id();
    return result(
        context,
        model,
        "clarify",
        question,
        List.of(),
        context.pending,
        List.of(
            new ChatResponse.Option("not-requested", "还没有申请"),
            new ChatResponse.Option("requested", "已提交退款申请")),
        start);
  }

  private ChatResponse answer(
      FaqEntry faq, Conversation context, ModelGateway.ModelInfo model, long start, String body) {
    var source =
        new ChatResponse.Source(
            faq.id(), faq.title(), faq.sourceLabel(), faq.sourceType(), faq.version());
    return result(context, model, "answer", body, List.of(source), null, List.of(), start);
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
