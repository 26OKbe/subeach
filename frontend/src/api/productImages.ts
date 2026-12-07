import { shallowRef } from "vue";

export interface ProductImage {
  url: string;
  sourceLabel: string;
  sourceUrl?: string;
}

type ImageIndex = Map<string, ProductImage>;

const imageHosts = [
  "m.media-amazon.com",
  "images-na.ssl-images-amazon.com",
  "images.amazon.com",
];
const sourceHosts = ["www.amazon.com", "amazon.com", "huggingface.co"];

function verifiedUrl(value: unknown, hosts: string[]): string | undefined {
  if (typeof value !== "string") return;
  try {
    const url = new URL(value);
    if (
      url.protocol === "https:" &&
      !url.port &&
      !url.username &&
      !url.password &&
      hosts.includes(url.hostname)
    ) {
      return url.href;
    }
  } catch {
    return;
  }
}

function parseEntry(
  entry: Record<string, unknown>,
  illustration: boolean,
): ProductImage | undefined {
  if (illustration) {
    if (
      typeof entry.url !== "string" ||
      !/^\/assets\/(?:[\w-]+\/)*[\w.-]+\.(?:webp|png|jpg|jpeg|avif)$/i.test(
        entry.url,
      ) ||
      typeof entry.label !== "string" ||
      !entry.label.trim()
    )
      return;
    return { url: entry.url, sourceLabel: entry.label.trim() };
  }
  const url = verifiedUrl(entry.url, imageHosts);
  const sourceUrl = verifiedUrl(entry.sourceUrl, sourceHosts);
  if (
    url &&
    sourceUrl &&
    typeof entry.sourceLabel === "string" &&
    entry.sourceLabel.trim()
  ) {
    return { url, sourceUrl, sourceLabel: entry.sourceLabel.trim() };
  }
}

function imageIndex(file: string, illustration: boolean) {
  const entries = shallowRef<ImageIndex>();
  let pending: Promise<void> | undefined;

  function load() {
    if (entries.value || pending) return pending;
    pending = fetch(file, { signal: AbortSignal.timeout(8000) })
      .then(async (response) => {
        if (!response.ok) return;
        const manifest = await response.json();
        if (
          manifest?.version !== 1 ||
          !manifest.items ||
          typeof manifest.items !== "object" ||
          Array.isArray(manifest.items)
        )
          return;
        const index: ImageIndex = new Map();
        for (const [id, raw] of Object.entries(manifest.items)) {
          if (!raw || typeof raw !== "object" || Array.isArray(raw)) continue;
          const image = parseEntry(
            raw as Record<string, unknown>,
            illustration,
          );
          if (image) index.set(id, image);
        }
        entries.value = index;
      })
      .catch(() => {
        /* A missing picture index must not interrupt shopping. */
      })
      .finally(() => {
        pending = undefined;
      });
    return pending;
  }
  return { entries, load };
}

export const productPhotos = imageIndex("/assets/product-images.json", false);
export const productIllustrations = imageIndex(
  "/assets/product-illustrations.json",
  true,
);
