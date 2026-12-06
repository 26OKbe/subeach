package edu.course.faq.api;

import java.util.Map;
import java.util.UUID;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.MethodArgumentNotValidException;
import org.springframework.web.bind.annotation.ExceptionHandler;
import org.springframework.web.bind.annotation.RestControllerAdvice;
import org.springframework.web.server.ResponseStatusException;

@RestControllerAdvice
public class ApiExceptionHandler {
  @ExceptionHandler(ResponseStatusException.class)
  ResponseEntity<Map<String, String>> status(ResponseStatusException error) {
    return ResponseEntity.status(error.getStatusCode())
        .body(
            Map.of(
                "requestId",
                UUID.randomUUID().toString(),
                "message",
                error.getReason() == null ? "请求失败" : error.getReason()));
  }

  @ExceptionHandler(MethodArgumentNotValidException.class)
  ResponseEntity<Map<String, String>> validation(MethodArgumentNotValidException error) {
    return ResponseEntity.badRequest()
        .body(
            Map.of(
                "requestId", UUID.randomUUID().toString(), "message", "请输入 1–500 个字符的问题，并检查请求字段。"));
  }
}
