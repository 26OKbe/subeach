package edu.course.faq.retrieval;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import java.io.IOException;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.net.http.HttpTimeoutException;
import java.time.Duration;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.Semaphore;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;
import org.springframework.web.server.ResponseStatusException;

/** Boundary to the local experimental worker. A failed neural request never falls back to BM25. */
@Service
public class ModelGateway {
  public record ModelInfo(
      String id,
      String label,
      String status,
      String modelVersion,
      String stage,
      boolean calibrated) {}

  public record Hit(String faqId, double score) {}

  public record Retrieval(String modelVersion, List<Hit> hits, String routeLabel) {}

  public static final String SERVICE_INTENT_MODEL = "bge-service-intent-v1";
  private static final String SERVICE_INTENT_STAGE = "service-intent-supervised";

  private static final Map<String, String> NEURAL_MODELS =
      Map.of(
          "scratch-modern-webfaq-probe-s42", "现代小模型 · 从零训练（FAQ 探针）",
          "bge-frozen-webfaq-probe-s42", "BGE · 冻结预训练（FAQ 探针）",
          "bge-finetune-webfaq-probe-s42", "BGE · FAQ 微调（开发探针）");
  public static final ModelInfo BM25 =
      new ModelInfo("bm25", "BM25 开发基线", "ready", "lucene-bm25-0.1", "development-baseline", false);
  public static final String NEURAL_STAGE = "general-faq-probe-bm25-guard-uncalibrated";

  private final ObjectMapper mapper;
  private final URI base;
  private final HttpClient client;
  private final Duration requestTimeout;
  private final Duration listingTimeout;
  private final Semaphore requests = new Semaphore(4);

  public ModelGateway(
      ObjectMapper mapper,
      @Value("${faq.worker-url}") String workerUrl,
      @Value("${faq.worker-timeout-ms:2000}") long timeoutMs,
      @Value("${faq.worker-listing-timeout-ms:500}") long listingMs) {
    this.mapper = mapper;
    this.base = URI.create(workerUrl.endsWith("/") ? workerUrl : workerUrl + "/");
    if (!"http".equals(base.getScheme())
        || base.getUserInfo() != null
        || !List.of("localhost", "127.0.0.1", "[::1]", "::1").contains(base.getHost())
        || base.getQuery() != null
        || base.getFragment() != null
        || !"/".equals(base.getPath())) {
      throw new IllegalArgumentException("Worker URL must be an HTTP loopback origin");
    }
    requestTimeout = Duration.ofMillis(Math.clamp(timeoutMs, 100, 5000));
    listingTimeout = Duration.ofMillis(Math.clamp(listingMs, 50, 750));
    client =
        HttpClient.newBuilder()
            .connectTimeout(Duration.ofMillis(300))
            .followRedirects(HttpClient.Redirect.NEVER)
            .build();
  }

  public List<ModelInfo> listing() {
    var known = new LinkedHashMap<String, ModelInfo>();
    known.put(BM25.id(), BM25);
    NEURAL_MODELS.entrySet().stream()
        .sorted(Map.Entry.comparingByKey())
        .forEach(
            entry ->
                known.put(
                    entry.getKey(),
                    new ModelInfo(
                        entry.getKey(),
                        entry.getValue(),
                        "unavailable",
                        "not-loaded",
                        NEURAL_STAGE,
                        false)));
    try {
      JsonNode payload =
          exchange(
              HttpRequest.newBuilder(base.resolve("models")).timeout(listingTimeout).GET().build());
      if (!payload.path("items").isArray()) return List.copyOf(known.values());
      for (JsonNode model : payload.path("items")) {
        String id = model.path("id").asText();
        if (validId(id)
            && !BM25.id().equals(id)
            && "ready".equals(model.path("status").asText())
            && !model.path("label").asText().isBlank()
            && model.path("label").asText().length() <= 160
            && !model.path("modelVersion").asText().isBlank()
            && model.path("modelVersion").asText().length() <= 160
            && faqStage(id, model.path("stage").asText())) {
          known.put(
              id,
              new ModelInfo(
                  id,
                  model.path("label").asText(),
                  "ready",
                  model.path("modelVersion").asText(),
                  onlineStage(model.path("stage").asText()),
                  false));
        }
      }
    } catch (ResponseStatusException unavailable) {
      // Keep explicit unavailable entries; listing does not claim that neural training succeeded.
    }
    if (known.values().stream()
        .anyMatch(model -> !BM25.id().equals(model.id()) && "ready".equals(model.status())))
      known.values().removeIf(model -> !"ready".equals(model.status()));
    return List.copyOf(known.values());
  }

  public ModelInfo select(String id) {
    String selected = id == null ? BM25.id() : id;
    if (BM25.id().equals(selected)) return BM25;
    if (!validId(selected)) {
      throw new ResponseStatusException(HttpStatus.UNPROCESSABLE_ENTITY, "该模型尚未部署");
    }
    return selectFrom(selected, listing());
  }

  public ModelInfo selectFrom(String id, List<ModelInfo> models) {
    if (!validId(id)) {
      throw new ResponseStatusException(HttpStatus.UNPROCESSABLE_ENTITY, "该模型尚未部署");
    }
    ModelInfo model =
        models.stream()
            .filter(item -> item.id().equals(id))
            .findFirst()
            .orElseThrow(
                () -> new ResponseStatusException(HttpStatus.UNPROCESSABLE_ENTITY, "该模型尚未部署"));
    if (!"ready".equals(model.status())) {
      throw new ResponseStatusException(HttpStatus.SERVICE_UNAVAILABLE, "所选模型暂不可用，请稍后重试或主动切换模型");
    }
    return model;
  }

  public Retrieval retrieve(ModelInfo model, String message) {
    try {
      String body =
          mapper.writeValueAsString(Map.of("modelId", model.id(), "message", message, "topK", 5));
      JsonNode payload =
          exchange(
              HttpRequest.newBuilder(base.resolve("retrieve"))
                  .timeout(requestTimeout)
                  .header("Content-Type", "application/json")
                  .POST(HttpRequest.BodyPublishers.ofString(body))
                  .build());
      if (!model.id().equals(payload.path("modelId").asText())
          || !faqStage(model.id(), payload.path("stage").asText())
          || !model.stage().equals(onlineStage(payload.path("stage").asText()))
          || !model.modelVersion().equals(payload.path("modelVersion").asText())
          || !payload.path("hits").isArray()
          || payload.path("hits").size() > 5) {
        throw invalidPayload();
      }
      var hits = new ArrayList<Hit>();
      for (JsonNode hit : payload.path("hits")) {
        if (hit.path("faqId").asText().isBlank()
            || !hit.path("score").isNumber()
            || !Double.isFinite(hit.path("score").asDouble())) throw invalidPayload();
        hits.add(new Hit(hit.path("faqId").asText(), hit.path("score").asDouble()));
      }
      String routeLabel = null;
      if (SERVICE_INTENT_MODEL.equals(model.id())) {
        JsonNode route = payload.path("route");
        routeLabel = route.path("label").asText();
        if (!validId(routeLabel)
            || !route.path("score").isNumber()
            || !Double.isFinite(route.path("score").asDouble())
            || !route.path("margin").isNumber()
            || !Double.isFinite(route.path("margin").asDouble())
            || route.path("margin").asDouble() < 0) throw invalidPayload();
      }
      return new Retrieval(payload.path("modelVersion").asText(), List.copyOf(hits), routeLabel);
    } catch (IOException error) {
      throw invalidPayload();
    }
  }

  private JsonNode exchange(HttpRequest request) {
    if (!requests.tryAcquire()) {
      throw new ResponseStatusException(HttpStatus.SERVICE_UNAVAILABLE, "模型服务繁忙，请稍后重试");
    }
    try {
      HttpResponse<String> response = client.send(request, HttpResponse.BodyHandlers.ofString());
      if (response.statusCode() != 200) {
        throw new ResponseStatusException(HttpStatus.SERVICE_UNAVAILABLE, "所选模型推理失败，请稍后重试");
      }
      if (response.body().length() > 65536) throw invalidPayload();
      JsonNode result = mapper.readTree(response.body());
      if (result == null || !result.isObject()) throw invalidPayload();
      return result;
    } catch (HttpTimeoutException error) {
      throw new ResponseStatusException(HttpStatus.GATEWAY_TIMEOUT, "所选模型响应超时，请稍后重试");
    } catch (InterruptedException error) {
      Thread.currentThread().interrupt();
      throw new ResponseStatusException(HttpStatus.SERVICE_UNAVAILABLE, "模型请求已中断");
    } catch (IOException error) {
      throw new ResponseStatusException(HttpStatus.SERVICE_UNAVAILABLE, "模型服务暂时无法连接");
    } finally {
      requests.release();
    }
  }

  private static boolean validId(String id) {
    return id != null && id.matches("[A-Za-z0-9][A-Za-z0-9._-]{0,63}");
  }

  private static boolean faqStage(String id, String stage) {
    if (SERVICE_INTENT_MODEL.equals(id)) return SERVICE_INTENT_STAGE.equals(stage);
    return List.of("general-faq-probe", "webfaq-expanded-development").contains(stage);
  }

  private static String onlineStage(String stage) {
    if (SERVICE_INTENT_STAGE.equals(stage)) return stage;
    return stage + "-bm25-guard-uncalibrated";
  }

  private ResponseStatusException invalidPayload() {
    return new ResponseStatusException(HttpStatus.BAD_GATEWAY, "模型服务返回了无效结果");
  }
}
