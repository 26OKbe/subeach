package edu.course.faq.product;

import java.text.Normalizer;
import java.util.Collection;
import java.util.HashMap;
import java.util.Locale;
import java.util.Map;
import java.util.Optional;
import java.util.regex.Pattern;

/** Resolve a catalogue ID or a distinctive model number written in a shopping question. */
final class ProductMentions {
  private static final Pattern TOKEN =
      Pattern.compile("(?<![a-z0-9-])(?:[a-z]{2}:)?[a-z0-9]+(?:-[a-z0-9]+)*(?![a-z0-9-])");
  private static final Pattern ACCESSORY_TARGET =
      Pattern.compile("\\b(?:for|compatible|compatibility|fits|replacement)\\b");
  private static final Pattern MODEL_SEGMENT = Pattern.compile("[a-z][0-9]|[0-9][a-z]");
  private static final String AMBIGUOUS = "";
  private final Map<String, String> items = new HashMap<>();

  ProductMentions(Collection<ProductCatalog.Product> products) {
    for (var product : products) {
      String id = normalize(product.id());
      add(id, product.id());
      if (id.matches("[a-z]{2}:[a-z0-9]{10}")) add(id.substring(3), product.id());
      // Text listing other devices a part fits cannot establish this part's own model.
      String ownTitle = ACCESSORY_TARGET.split(normalize(product.title()), 2)[0];
      var tokens = TOKEN.matcher(ownTitle);
      while (tokens.find()) {
        String token = tokens.group();
        if (token.length() >= 6 && token.contains("-") && MODEL_SEGMENT.matcher(token).find()) {
          add(token, product.id());
        }
      }
    }
  }

  Optional<String> resolve(String question) {
    var tokens = TOKEN.matcher(normalize(question));
    String selected = null;
    while (tokens.find()) {
      String candidate = items.get(tokens.group());
      if (candidate == null) continue;
      if (candidate.equals(AMBIGUOUS) || (selected != null && !selected.equals(candidate))) {
        return Optional.empty();
      }
      selected = candidate;
    }
    return Optional.ofNullable(selected);
  }

  private void add(String token, String id) {
    items.merge(token, id, (a, b) -> a.equals(b) ? a : AMBIGUOUS);
  }

  private static String normalize(String value) {
    return Normalizer.normalize(value, Normalizer.Form.NFKC)
        .toLowerCase(Locale.ROOT)
        .replaceAll("[‐‑‒–—−]", "-");
  }
}
