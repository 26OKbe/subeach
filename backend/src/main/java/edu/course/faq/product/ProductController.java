package edu.course.faq.product;

import java.util.Map;
import org.springframework.http.HttpStatus;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.server.ResponseStatusException;

@RestController
@RequestMapping("/api/v1/products")
public class ProductController {
  private final ProductCatalog catalog;
  private final ProductModelGateway models;

  public ProductController(ProductCatalog catalog, ProductModelGateway models) {
    this.catalog = catalog;
    this.models = models;
  }

  public record SearchResult(
      String status,
      java.util.List<ProductCatalog.Product> items,
      long total,
      int catalogTotal,
      int offset,
      int limit,
      String searchMethod,
      String modelId,
      String modelVersion,
      String resultKind,
      String notice) {}

  @GetMapping("/models")
  public Map<String, Object> models() {
    return Map.of("items", models.listing());
  }

  public SearchResult search(String q, String modelId, int offset, int limit) {
    return search(q, modelId, "", offset, limit);
  }

  @GetMapping
  public SearchResult search(
      @RequestParam(defaultValue = "") String q,
      @RequestParam(defaultValue = "bm25-product") String modelId,
      @RequestParam(defaultValue = "") String category,
      @RequestParam(defaultValue = "0") int offset,
      @RequestParam(defaultValue = "12") int limit) {
    if (q.length() > 200
        || offset < 0
        || offset > 4988
        || limit < 1
        || limit > 12
        || (!category.isEmpty() && !category.matches("[a-z][a-z0-9-]{0,39}")))
      throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "请检查搜索词和分页参数");
    var model = models.select(modelId);
    boolean neural = !model.id().equals(ProductModelGateway.BM25.id()) && !q.isBlank();
    if (neural && !category.isEmpty()) {
      throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "品类内搜索请使用关键词检索");
    }
    if (neural && offset != 0)
      throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "语义检索仅返回前12条候选");
    ProductCatalog.Result result;
    if (neural) {
      var size = catalog.search("", 0, 1).catalogTotal();
      var items =
          models.retrieve(model, q.strip(), limit).stream().map(this::rankedProduct).toList();
      result = new ProductCatalog.Result(items, items.size(), size);
    } else result = catalog.search(q.strip(), offset, limit, category);
    return new SearchResult(
        result.catalogTotal() > 0 ? "ready" : "not-loaded",
        result.items(),
        result.total(),
        result.catalogTotal(),
        offset,
        limit,
        q.isBlank() ? "资料浏览" : model.label(),
        model.id(),
        model.modelVersion(),
        neural ? "ranked-candidates" : "matches",
        "Amazon ESCI 历史英文商品。展示目录共 " + result.catalogTotal() + " 件。价格、库存和售后政策以商家页面为准。");
  }

  @GetMapping("/{id}")
  public ProductCatalog.Product detail(@PathVariable String id) {
    return catalog.find(id);
  }

  private ProductCatalog.Product rankedProduct(String id) {
    try {
      return catalog.find(id);
    } catch (ResponseStatusException error) {
      if (error.getStatusCode() == HttpStatus.NOT_FOUND)
        throw new ResponseStatusException(HttpStatus.BAD_GATEWAY, "商品模型索引与资料版本不一致");
      throw error;
    }
  }
}
