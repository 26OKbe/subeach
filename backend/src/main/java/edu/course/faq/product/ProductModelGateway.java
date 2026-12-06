package edu.course.faq.product;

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
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.concurrent.Semaphore;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;
import org.springframework.web.server.ResponseStatusException;

/** Separate worker and model namespace: product relevance is not FAQ answer confidence. */
@Service
public class ProductModelGateway {
  public record Model(String id, String label, String status, String modelVersion) {}

  public static final Model BM25 =
      new Model("bm25-product", "BM25 · 商品关键词", "ready", "lucene-english-bm25-v1");
  private final ObjectMapper mapper;
  private final URI base;
  private final HttpClient client;
  private final Semaphore permits = new Semaphore(4);

  public ProductModelGateway(
      ObjectMapper mapper,
      @Value("${faq.product-worker-url:http://127.0.0.1:8092}") String workerUrl) {
    this.mapper = mapper;
    base = URI.create(workerUrl.endsWith("/") ? workerUrl : workerUrl + "/");
    if (!"http".equals(base.getScheme())
        || base.getUserInfo() != null
        || !List.of("localhost", "127.0.0.1", "[::1]", "::1").contains(base.getHost())
        || base.getQuery() != null
        || base.getFragment() != null
        || !"/".equals(base.getPath()))
      throw new IllegalArgumentException("Product worker must be an HTTP loopback origin");
    client =
        HttpClient.newBuilder()
            .connectTimeout(Duration.ofMillis(300))
            .followRedirects(HttpClient.Redirect.NEVER)
            .build();
  }

  public List<Model> listing() {
    var models = new ArrayList<Model>();
    models.add(BM25);
    try {
      var body =
          exchange(
              HttpRequest.newBuilder(base.resolve("models"))
                  .timeout(Duration.ofMillis(750))
                  .GET()
                  .build());
      var ids = new HashSet<String>();
      ids.add(BM25.id());
      if (body.path("items").isArray())
        for (var item : body.path("items")) {
          String id = item.path("id").asText();
          if (id.matches("[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
              && "ready".equals(item.path("status").asText())
              && item.path("stage").asText().startsWith("product-search-")
              && bounded(item.path("label").asText())
              && bounded(item.path("modelVersion").asText())
              && ids.add(id))
            models.add(
                new Model(
                    id, item.path("label").asText(), "ready", item.path("modelVersion").asText()));
        }
    } catch (ResponseStatusException unavailable) {
      // No invented trained-model entries while the product worker is unavailable.
    }
    return List.copyOf(models);
  }

  public Model select(String id) {
    if (BM25.id().equals(id)) return BM25;
    return listing().stream()
        .filter(model -> model.id().equals(id))
        .findFirst()
        .orElseThrow(
            () -> new ResponseStatusException(HttpStatus.UNPROCESSABLE_ENTITY, "商品模型尚未就绪，请刷新模型列表"));
  }

  public List<String> retrieve(Model model, String query, int limit) {
    try {
      var body =
          mapper.writeValueAsString(Map.of("modelId", model.id(), "message", query, "topK", limit));
      var response =
          exchange(
              HttpRequest.newBuilder(base.resolve("retrieve"))
                  .timeout(Duration.ofSeconds(5))
                  .header("Content-Type", "application/json")
                  .POST(HttpRequest.BodyPublishers.ofString(body))
                  .build());
      if (!model.id().equals(response.path("modelId").asText())
          || !model.modelVersion().equals(response.path("modelVersion").asText())
          || !response.path("stage").asText().startsWith("product-search-")
          || !response.path("hits").isArray()
          || response.path("hits").size() > limit) throw invalid();
      var ids = new ArrayList<String>();
      for (var hit : response.path("hits")) {
        String id = hit.path("faqId").asText();
        if (!id.matches("[A-Za-z0-9:_-]{1,160}")
            || ids.contains(id)
            || !hit.path("score").isNumber()
            || !Double.isFinite(hit.path("score").asDouble())) throw invalid();
        ids.add(id);
      }
      return List.copyOf(ids);
    } catch (IOException error) {
      throw invalid();
    }
  }

  private JsonNode exchange(HttpRequest request) {
    if (!permits.tryAcquire())
      throw new ResponseStatusException(HttpStatus.SERVICE_UNAVAILABLE, "商品模型服务繁忙");
    try {
      var response = client.send(request, HttpResponse.BodyHandlers.ofString());
      if (response.statusCode() != 200)
        throw new ResponseStatusException(HttpStatus.SERVICE_UNAVAILABLE, "商品模型推理失败");
      if (response.body().length() > 65536) throw invalid();
      var body = mapper.readTree(response.body());
      if (body == null || !body.isObject()) throw invalid();
      return body;
    } catch (HttpTimeoutException error) {
      throw new ResponseStatusException(HttpStatus.GATEWAY_TIMEOUT, "商品模型响应超时，请重试");
    } catch (InterruptedException error) {
      Thread.currentThread().interrupt();
      throw new ResponseStatusException(HttpStatus.SERVICE_UNAVAILABLE, "商品检索已中断");
    } catch (IOException error) {
      throw new ResponseStatusException(HttpStatus.SERVICE_UNAVAILABLE, "商品模型暂时无法连接");
    } finally {
      permits.release();
    }
  }

  private static boolean bounded(String text) {
    return !text.isBlank() && text.length() <= 160;
  }

  private static ResponseStatusException invalid() {
    return new ResponseStatusException(HttpStatus.BAD_GATEWAY, "商品模型返回无效结果");
  }
}
