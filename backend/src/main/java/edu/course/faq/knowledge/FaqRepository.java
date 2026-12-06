package edu.course.faq.knowledge;

import com.fasterxml.jackson.core.type.TypeReference;
import com.fasterxml.jackson.databind.ObjectMapper;
import java.io.IOException;
import java.nio.file.Path;
import java.util.List;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Repository;

@Repository
public class FaqRepository {
  private final List<FaqEntry> entries;

  public FaqRepository(ObjectMapper mapper, @Value("${faq.data-path}") String path)
      throws IOException {
    entries =
        List.copyOf(
            mapper.readValue(Path.of(path).toFile(), new TypeReference<List<FaqEntry>>() {}));
    if (entries.isEmpty()
        || entries.stream().map(FaqEntry::id).distinct().count() != entries.size()) {
      throw new IllegalArgumentException("Knowledge file must contain unique FAQ identifiers");
    }
  }

  public List<FaqEntry> findAll() {
    return entries;
  }

  public FaqEntry findById(String id) {
    return entries.stream().filter(item -> item.id().equals(id)).findFirst().orElseThrow();
  }
}
