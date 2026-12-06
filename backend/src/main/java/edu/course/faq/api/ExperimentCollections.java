package edu.course.faq.api;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;
import org.springframework.web.server.ResponseStatusException;

/** Fixed local directory of separately evaluated datasets; no HTTP-supplied paths. */
@Service
public class ExperimentCollections {
  private final Path directory;
  private final ObjectMapper mapper;
  private final ExperimentService original;

  public ExperimentCollections(
      ObjectMapper mapper,
      ExperimentService original,
      @Value("${faq.experiment-collections-path:../experiments/benchmarks/collections}")
          String directory) {
    this.mapper = mapper;
    this.original = original;
    this.directory = Path.of(directory).toAbsolutePath().normalize();
  }

  private JsonNode read(String id) throws IOException {
    if (!id.matches("[a-z0-9][a-z0-9-]{0,63}"))
      throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "无效实验编号");
    Path file = directory.resolve(id + ".json");
    if (!Files.isRegularFile(file))
      throw new ResponseStatusException(HttpStatus.NOT_FOUND, "该实验尚无结果");
    if (!file.toRealPath().startsWith(directory.toRealPath()) || Files.size(file) > 4194304)
      throw new IOException("Invalid collection file");
    JsonNode value = mapper.readTree(file.toFile());
    if (value == null
        || !value.isObject()
        || !value.path("dataset").isObject()
        || !value.path("runs").isArray()
        || value.path("status").asText().isBlank()
        || value.path("stage").asText().isBlank()
        || value.path("notice").asText().isBlank())
      throw new IOException("Invalid collection schema");
    return value;
  }

  public Object get(String id) {
    if (id.equals("webfaq-probe")) return original.latest();
    try {
      return read(id);
    } catch (IOException error) {
      throw new ResponseStatusException(HttpStatus.SERVICE_UNAVAILABLE, "实验文件暂时无法读取");
    }
  }

  public Map<String, Object> listing() {
    var items = new ArrayList<Map<String, Object>>();
    items.add(
        Map.of(
            "id", "webfaq-probe", "label", "WebFAQ 初始探针 · 128 查询", "stage", "general-faq-probe"));
    if (Files.isDirectory(directory)) {
      try (var files = Files.list(directory)) {
        for (var file : files.sorted().toList()) {
          String filename = file.getFileName().toString();
          if (!filename.matches("[a-z0-9][a-z0-9-]{0,63}\\.json")) continue;
          String id = filename.substring(0, filename.length() - 5);
          if (id.equals("webfaq-probe")) continue;
          try {
            var value = read(id);
            items.add(
                Map.of(
                    "id",
                    id,
                    "label",
                    value.path("dataset").path("name").asText(id),
                    "stage",
                    value.path("stage").asText(),
                    "status",
                    value.path("status").asText()));
          } catch (IOException | ResponseStatusException error) {
            /* Incomplete files are not selectable. */
          }
        }
      } catch (IOException error) {
        /* Preserve the original verified collection. */
      }
    }
    return Map.of("items", List.copyOf(items), "defaultId", "webfaq-probe");
  }
}
