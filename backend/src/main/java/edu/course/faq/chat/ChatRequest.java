package edu.course.faq.chat;

import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.Size;

public record ChatRequest(
    @NotBlank @Size(max = 500) String message,
    @Size(max = 128) String sessionId,
    @Size(max = 128) String clarificationId,
    @Size(max = 64) String optionId,
    @Size(max = 64) String modelId) {}
