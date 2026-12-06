package edu.course.faq.api;

import edu.course.faq.chat.ChatRequest;
import edu.course.faq.chat.ChatResponse;
import edu.course.faq.chat.ChatService;
import edu.course.faq.chat.CompareRequest;
import edu.course.faq.chat.CompareResponse;
import edu.course.faq.knowledge.FaqRepository;
import edu.course.faq.retrieval.ModelGateway;
import jakarta.servlet.http.HttpSession;
import jakarta.validation.Valid;
import java.util.Map;
import org.springframework.web.bind.annotation.*;

@RestController
@RequestMapping("/api/v1")
public class ApiController {
  private final ChatService chat;
  private final FaqRepository repository;
  private final ModelGateway models;
  private final ExperimentService experiments;
  private final ExperimentCollections collections;

  public ApiController(
      ChatService chat,
      FaqRepository repository,
      ModelGateway models,
      ExperimentService experiments,
      ExperimentCollections collections) {
    this.chat = chat;
    this.repository = repository;
    this.models = models;
    this.experiments = experiments;
    this.collections = collections;
  }

  @PostMapping("/chat")
  public ChatResponse chat(@Valid @RequestBody ChatRequest request, HttpSession session)
      throws Exception {
    return chat.reply(request, session);
  }

  @DeleteMapping("/session")
  public Map<String, String> reset(HttpSession session) {
    session.invalidate();
    return Map.of("status", "reset");
  }

  @GetMapping("/knowledge")
  public Map<String, Object> knowledge() {
    return Map.of(
        "items",
        repository.findAll(),
        "total",
        repository.findAll().size(),
        "version",
        "seed-v1",
        "sourceType",
        "synthetic-demo");
  }

  @GetMapping("/models")
  public Map<String, Object> models() {
    var listing = models.listing();
    long neuralModelsLoaded =
        listing.stream()
            .filter(model -> !model.id().equals("bm25") && model.status().equals("ready"))
            .count();
    return Map.of(
        "items",
        listing,
        "stage",
        "development-demo",
        "formalDomainTrainingCompleted",
        false,
        "neuralModelsLoaded",
        neuralModelsLoaded,
        "notice",
        "当前为公开中文FAQ训练模型与演示政策库；商品领域模型在商品资料页单独选择。FAQ决策尚未校准，相似度不是正确概率。");
  }

  @PostMapping("/compare")
  public CompareResponse compare(@Valid @RequestBody CompareRequest request) {
    return chat.compare(request);
  }

  @GetMapping("/experiments")
  public Object experiments(@RequestParam(defaultValue = "webfaq-probe") String collection) {
    return collections.get(collection);
  }

  @GetMapping("/experiments/catalog")
  public Object experimentCatalog() {
    return collections.listing();
  }

  @GetMapping("/benchmarks/latency")
  public Object latency() {
    return experiments.latency();
  }
}
