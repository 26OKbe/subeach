package edu.course.faq.product;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import jakarta.annotation.PreDestroy;
import java.io.IOException;
import java.net.URI;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import java.util.Set;
import org.apache.lucene.analysis.en.EnglishAnalyzer;
import org.apache.lucene.document.Document;
import org.apache.lucene.document.Field;
import org.apache.lucene.document.StringField;
import org.apache.lucene.document.TextField;
import org.apache.lucene.index.DirectoryReader;
import org.apache.lucene.index.IndexWriter;
import org.apache.lucene.index.IndexWriterConfig;
import org.apache.lucene.index.Term;
import org.apache.lucene.queryparser.classic.MultiFieldQueryParser;
import org.apache.lucene.queryparser.classic.QueryParser;
import org.apache.lucene.search.BooleanClause;
import org.apache.lucene.search.BooleanQuery;
import org.apache.lucene.search.IndexSearcher;
import org.apache.lucene.search.Query;
import org.apache.lucene.search.TermQuery;
import org.apache.lucene.search.TotalHits;
import org.apache.lucene.search.similarities.BM25Similarity;
import org.apache.lucene.store.ByteBuffersDirectory;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;
import org.springframework.web.server.ResponseStatusException;

/** Historical dataset product facts, kept separate from the demo store's policies. */
@Service
public class ProductCatalog implements AutoCloseable {
  public record Product(
      String id,
      String title,
      String brand,
      String description,
      String locale,
      String sourceUrl,
      String sourceDataset,
      String datasetRevision,
      String snapshotNote,
      Map<String, String> attributes) {}

  public record Result(List<Product> items, long total, int catalogTotal) {}

  private final ObjectMapper mapper;
  private final Path path;
  private final Path categoriesPath;
  private final boolean requireCategories;
  private Set<String> categoryIds = Set.of();
  private final EnglishAnalyzer analyzer = new EnglishAnalyzer();
  private final Map<String, Product> products = new LinkedHashMap<>();
  private ProductMentions mentions = new ProductMentions(List.of());
  private ByteBuffersDirectory directory;
  private DirectoryReader reader;
  private IndexSearcher searcher;
  private long loadedStamp = -1;
  private long loadedCategoryStamp = -1;

  public ProductCatalog(ObjectMapper mapper, String path) {
    this(mapper, path, "");
  }

  @Autowired
  public ProductCatalog(
      ObjectMapper mapper,
      @Value("${faq.products-path:../data/processed/esci-us-products-v1/products.demo.jsonl}")
          String path,
      @Value("${faq.product-categories-path:}") String categoriesPath) {
    this.mapper = mapper;
    this.path = Path.of(path).toAbsolutePath().normalize();
    this.requireCategories = !categoriesPath.isBlank();
    this.categoriesPath =
        requireCategories
            ? Path.of(categoriesPath).toAbsolutePath().normalize()
            : this.path.resolveSibling("product-categories.json");
  }

  private static String text(JsonNode node, String field, int limit) throws IOException {
    String value = node.path(field).asText("").strip();
    if (value.length() > limit) throw new IOException("Product field too long");
    return value;
  }

  private static String safeUrl(String value) {
    try {
      URI uri = URI.create(value);
      if ("https".equals(uri.getScheme())
          && uri.getUserInfo() == null
          && List.of("www.amazon.com", "amazon.com", "github.com").contains(uri.getHost()))
        return value;
    } catch (IllegalArgumentException ignored) {
    }
    return "";
  }

  private synchronized void refresh() throws IOException {
    if (!Files.exists(path)) {
      closeIndex();
      products.clear();
      mentions = new ProductMentions(List.of());
      loadedStamp = -1;
      loadedCategoryStamp = -1;
      categoryIds = Set.of();
      return;
    }
    long stamp = Files.getLastModifiedTime(path).toMillis();
    long categoryStamp =
        Files.exists(categoriesPath) ? Files.getLastModifiedTime(categoriesPath).toMillis() : -1;
    if (categoryStamp == -1 && requireCategories)
      throw new IOException("Missing configured categories");
    if (stamp == loadedStamp && categoryStamp == loadedCategoryStamp) return;
    if (!Files.isRegularFile(path) || Files.size(path) > 64L * 1024 * 1024)
      throw new IOException("Invalid catalog size");
    var next = new LinkedHashMap<String, Product>();
    var documents = new ArrayList<Document>();
    var nextCategories = new HashSet<String>();
    JsonNode assignments = null;
    if (categoryStamp != -1) {
      if (Files.size(categoriesPath) > 2 * 1024 * 1024)
        throw new IOException("Invalid category file size");
      var mapping = mapper.readTree(categoriesPath.toFile());
      if (mapping.path("version").asInt() != 1
          || !mapping.path("categories").isArray()
          || !mapping.path("items").isObject()) throw new IOException("Invalid category file");
      for (var group : mapping.get("categories")) {
        String key = group.path("id").asText("");
        if (!key.matches("[a-z][a-z0-9-]{0,39}") || !nextCategories.add(key)) {
          throw new IOException("Invalid category ID");
        }
      }
      assignments = mapping.get("items");
    }
    try (var lines = Files.newBufferedReader(path)) {
      String line;
      while ((line = lines.readLine()) != null) {
        if (line.isBlank()) continue;
        if (line.length() > 100000 || next.size() >= 5000)
          throw new IOException("Catalog limit exceeded");
        JsonNode node = mapper.readTree(line);
        String id = text(node, "id", 160), title = text(node, "title", 2000);
        if (!id.matches("[A-Za-z0-9:_-]{1,160}") || title.isBlank() || next.containsKey(id))
          throw new IOException("Invalid product identity");
        var attributes = new LinkedHashMap<String, String>();
        if (node.path("attributes").isObject()) {
          var fields = node.path("attributes").fields();
          while (fields.hasNext()) {
            var entry = fields.next();
            if (attributes.size() < 20
                && entry.getKey().length() <= 100
                && entry.getValue().isTextual()
                && entry.getValue().asText().length() <= 4000)
              attributes.put(entry.getKey(), entry.getValue().asText());
          }
        }
        var product =
            new Product(
                id,
                title,
                text(node, "brand", 1000),
                text(node, "description", 30000),
                text(node, "locale", 20),
                safeUrl(text(node, "sourceUrl", 2000)),
                text(node, "sourceDataset", 200),
                text(node, "datasetRevision", 200),
                text(node, "snapshotNote", 2000),
                Map.copyOf(attributes));
        if (product.sourceDataset().isBlank() || product.datasetRevision().isBlank())
          throw new IOException("Product provenance missing");
        next.put(id, product);
        var doc = new Document();
        doc.add(new StringField("id", id, Field.Store.YES));
        if (assignments != null) {
          String group = assignments.path(id).asText("");
          if (!nextCategories.contains(group))
            throw new IOException("Missing or unknown product category");
          doc.add(new StringField("category", group, Field.Store.NO));
        }
        doc.add(new TextField("title", title, Field.Store.NO));
        doc.add(new TextField("brand", product.brand(), Field.Store.NO));
        String retrievalText = text(node, "retrievalText", 60000);
        doc.add(
            new TextField(
                "content",
                retrievalText.isBlank() ? product.description() : retrievalText,
                Field.Store.NO));
        documents.add(doc);
      }
    }
    if (assignments != null && assignments.size() != next.size())
      throw new IOException("Catalogue/category IDs differ");
    var nextDirectory = new ByteBuffersDirectory();
    DirectoryReader nextReader = null;
    try {
      try (var writer = new IndexWriter(nextDirectory, new IndexWriterConfig(analyzer))) {
        for (var doc : documents) writer.addDocument(doc);
      }
      nextReader = DirectoryReader.open(nextDirectory);
      var nextSearcher = new IndexSearcher(nextReader);
      nextSearcher.setSimilarity(new BM25Similarity(1.2f, 0.75f));
      closeIndex();
      products.clear();
      products.putAll(next);
      mentions = new ProductMentions(next.values());
      directory = nextDirectory;
      reader = nextReader;
      searcher = nextSearcher;
      loadedStamp = stamp;
      loadedCategoryStamp = categoryStamp;
      categoryIds = Set.copyOf(nextCategories);
    } catch (IOException | RuntimeException error) {
      if (nextReader != null) nextReader.close();
      nextDirectory.close();
      throw error;
    }
  }

  public synchronized Result search(String query, int offset, int limit) {
    return search(query, offset, limit, "");
  }

  public synchronized Result search(String query, int offset, int limit, String category) {
    try {
      refresh();
      if (!category.isEmpty() && !categoryIds.contains(category)) {
        throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "未找到该商品品类，请刷新商品库");
      }
      if (searcher == null || (query.isBlank() && category.isEmpty()))
        return new Result(
            products.values().stream().skip(offset).limit(limit).toList(),
            products.size(),
            products.size());
      var parser =
          new MultiFieldQueryParser(
              new String[] {"title", "brand", "content"},
              analyzer,
              Map.of("title", 2f, "brand", 1.5f, "content", 1f));
      Query filter = new TermQuery(new Term("category", category));
      Query search = query.isBlank() ? filter : parser.parse(QueryParser.escape(query));
      if (!category.isEmpty() && !query.isBlank()) {
        search =
            new BooleanQuery.Builder()
                .add(search, BooleanClause.Occur.MUST)
                .add(filter, BooleanClause.Occur.FILTER)
                .build();
      }
      var hits = searcher.search(search, Math.min(5000, offset + limit));
      var result = new ArrayList<Product>();
      for (int i = offset; i < hits.scoreDocs.length; i++)
        result.add(products.get(searcher.storedFields().document(hits.scoreDocs[i].doc).get("id")));
      long count =
          hits.totalHits.relation == TotalHits.Relation.EQUAL_TO
              ? hits.totalHits.value
              : searcher.count(search);
      return new Result(result, count, products.size());
    } catch (ResponseStatusException error) {
      throw error;
    } catch (Exception error) {
      throw new ResponseStatusException(HttpStatus.SERVICE_UNAVAILABLE, "商品资料暂时无法读取，请稍后重试");
    }
  }

  public synchronized Product find(String id) {
    try {
      refresh();
    } catch (IOException error) {
      throw new ResponseStatusException(HttpStatus.SERVICE_UNAVAILABLE, "商品资料暂时无法读取");
    }
    var product = products.get(id);
    if (product == null) throw new ResponseStatusException(HttpStatus.NOT_FOUND, "未找到该商品资料");
    return product;
  }

  public synchronized Optional<Product> mentionedIn(String question) {
    try {
      refresh();
    } catch (IOException error) {
      throw new ResponseStatusException(HttpStatus.SERVICE_UNAVAILABLE, "商品资料暂时无法读取");
    }
    return mentions.resolve(question).map(products::get);
  }

  private void closeIndex() throws IOException {
    if (reader != null) reader.close();
    if (directory != null) directory.close();
    reader = null;
    directory = null;
    searcher = null;
  }

  @PreDestroy
  public synchronized void close() throws IOException {
    closeIndex();
    analyzer.close();
  }
}
