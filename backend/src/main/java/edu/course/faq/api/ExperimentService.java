package edu.course.faq.api;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;
import java.util.Map;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Service;

/** Reads only the configured local aggregate, never a path supplied by an HTTP caller. */
@Service
public class ExperimentService {
  private final ObjectMapper mapper;
  private final Path path;
  private final Path latencyPath;

  public ExperimentService(
      ObjectMapper mapper,
      @Value("${faq.experiments-path}") String path,
      @Value("${faq.online-latency-path}") String latencyPath) {
    this.mapper = mapper;
    this.path = Path.of(path).toAbsolutePath().normalize();
    this.latencyPath = Path.of(latencyPath).toAbsolutePath().normalize();
  }

  public Object latest() {
    if (!Files.exists(path)) {
      return Map.of("status", "not-run", "runs", List.of(), "message", "深度学习实验尚未运行；不展示预填指标。");
    }
    try {
      if (!Files.isRegularFile(path) || Files.size(path) > 1048576)
        throw new IOException("Invalid aggregate size");
      JsonNode result = mapper.readTree(path.toFile());
      if (result == null
          || !result.isObject()
          || !"probe-complete".equals(result.path("status").asText())
          || !"general-faq-probe".equals(result.path("stage").asText())
          || !result.path("dataset").isObject()
          || !result.path("runs").isArray()
          || result.path("notice").asText().isBlank())
        throw new IOException("Invalid aggregate schema");
      // Preserve offline method IDs/labels: Python BM25 metrics are not the online Lucene model.
      return result;
    } catch (IOException error) {
      return Map.of(
          "status", "unavailable", "runs", List.of(), "message", "实验结果文件暂时无法读取；不展示不完整指标。");
    }
  }

  public Object latency() {
    if (!Files.exists(latencyPath)) {
      return Map.of("status", "not-run", "runs", List.of(), "message", "线上延迟测量尚未运行。");
    }
    try {
      if (!Files.isRegularFile(latencyPath) || Files.size(latencyPath) > 1048576)
        throw new IOException("Invalid latency aggregate size");
      JsonNode result = mapper.readTree(latencyPath.toFile());
      if (result == null
          || !result.isObject()
          || !List.of("completed", "completed-with-errors").contains(result.path("status").asText())
          || !"local-online-latency".equals(result.path("stage").asText())
          || !result.path("benchmark").isObject()
          || !result.path("runs").isArray()
          || result.path("notice").asText().isBlank())
        throw new IOException("Invalid latency aggregate schema");
      return result;
    } catch (IOException error) {
      return Map.of(
          "status", "unavailable", "runs", List.of(), "message", "线上延迟文件暂时无法读取；不展示不完整指标。");
    }
  }
}
