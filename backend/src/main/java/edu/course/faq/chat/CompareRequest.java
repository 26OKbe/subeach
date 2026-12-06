package edu.course.faq.chat;

import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Size;
import java.util.List;

public record CompareRequest(
    @NotBlank @Size(max = 500) String message,
    @NotNull @Size(min = 1, max = 4) List<@NotBlank @Size(max = 64) String> modelIds) {}
