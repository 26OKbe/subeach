package edu.course.faq.chat;

import java.util.List;

public record CompareResponse(List<Item> items, String knowledgeVersion, String notice) {
  public record Item(
      String modelId, String label, String status, ChatResponse response, String error) {}
}
