package edu.course.faq.knowledge;

import java.util.List;

public record FaqEntry(
    String id,
    String title,
    String intent,
    String category,
    String question,
    List<String> aliases,
    String answer,
    String sourceType,
    String sourceLabel,
    String version) {}
