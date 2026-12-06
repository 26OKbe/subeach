package edu.course.faq.chat;

import java.util.List;

public record ChatResponse(
    String requestId,
    String sessionId,
    String action,
    String answer,
    List<Source> sources,
    String modelVersion,
    String knowledgeVersion,
    long latencyMs,
    String clarificationId,
    List<Option> options,
    String stage) {
  public record Source(
      String faqId, String title, String sourceLabel, String sourceType, String version) {}

  public record Option(String id, String label) {}
}
