package edu.course.faq.retrieval;

import edu.course.faq.knowledge.FaqEntry;
import edu.course.faq.knowledge.FaqRepository;
import jakarta.annotation.PreDestroy;
import java.io.IOException;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import org.apache.lucene.analysis.Analyzer;
import org.apache.lucene.analysis.cjk.CJKAnalyzer;
import org.apache.lucene.document.Document;
import org.apache.lucene.document.Field;
import org.apache.lucene.document.StringField;
import org.apache.lucene.document.TextField;
import org.apache.lucene.index.DirectoryReader;
import org.apache.lucene.index.IndexWriter;
import org.apache.lucene.index.IndexWriterConfig;
import org.apache.lucene.queryparser.classic.MultiFieldQueryParser;
import org.apache.lucene.queryparser.classic.ParseException;
import org.apache.lucene.queryparser.classic.QueryParser;
import org.apache.lucene.search.IndexSearcher;
import org.apache.lucene.search.similarities.BM25Similarity;
import org.apache.lucene.store.ByteBuffersDirectory;
import org.springframework.stereotype.Service;

@Service
public class Bm25Retriever {
  public record Hit(FaqEntry faq, float score) {}

  private final FaqRepository repository;
  private final Analyzer analyzer = new CJKAnalyzer();
  private final ByteBuffersDirectory directory = new ByteBuffersDirectory();
  private final DirectoryReader reader;
  private final IndexSearcher searcher;

  public Bm25Retriever(FaqRepository repository) throws IOException {
    this.repository = repository;
    try (var writer = new IndexWriter(directory, new IndexWriterConfig(analyzer))) {
      for (var faq : repository.findAll()) {
        var document = new Document();
        document.add(new StringField("id", faq.id(), Field.Store.YES));
        document.add(new TextField("title", faq.title(), Field.Store.NO));
        document.add(new TextField("question", faq.question(), Field.Store.NO));
        document.add(new TextField("aliases", String.join(" ", faq.aliases()), Field.Store.NO));
        writer.addDocument(document);
      }
    }
    reader = DirectoryReader.open(directory);
    searcher = new IndexSearcher(reader);
    searcher.setSimilarity(new BM25Similarity(1.2f, 0.75f));
  }

  public List<Hit> search(String text, int limit) throws IOException, ParseException {
    var parser =
        new MultiFieldQueryParser(
            new String[] {"title", "question", "aliases"},
            analyzer,
            Map.of("title", 2.0f, "question", 1.5f, "aliases", 1.0f));
    var query = parser.parse(QueryParser.escape(text));
    var hits = searcher.search(query, Math.min(limit, 10));
    var results = new ArrayList<Hit>();
    for (var hit : hits.scoreDocs) {
      var id = searcher.storedFields().document(hit.doc).get("id");
      results.add(new Hit(repository.findById(id), hit.score));
    }
    return results;
  }

  @PreDestroy
  public void close() throws IOException {
    reader.close();
    directory.close();
    analyzer.close();
  }
}
