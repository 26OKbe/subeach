import { onMounted, ref, shallowRef } from "vue";

interface Category {
  id: string;
  label: string;
  featuredId?: string;
}

const categories = shallowRef<Category[]>([]);
const loading = ref(false);
const failed = ref(false);

async function load() {
  if (loading.value || categories.value.length) return;
  loading.value = true;
  failed.value = false;
  try {
    const response = await fetch("/assets/product-categories.json", {
      signal: AbortSignal.timeout(8000),
    });
    if (!response.ok) throw new Error("Category list unavailable");
    const data = await response.json();
    if (
      data?.version !== 1 ||
      !Array.isArray(data.categories) ||
      !data.items ||
      typeof data.items !== "object"
    )
      throw new Error("Invalid category file");
    const parsed: Category[] = [];
    for (const category of data.categories) {
      if (
        typeof category?.id !== "string" ||
        !/^[a-z][a-z0-9-]{0,39}$/.test(category.id) ||
        typeof category.label !== "string" ||
        !category.label.trim() ||
        parsed.some((item) => item.id === category.id)
      )
        throw new Error("Invalid category");
      parsed.push({
        id: category.id,
        label: category.label,
        featuredId:
          typeof category.featuredId === "string" &&
          data.items[category.featuredId] === category.id
            ? category.featuredId
            : undefined,
      });
    }
    if (!parsed.length) throw new Error("Empty category list");
    categories.value = parsed;
  } catch {
    failed.value = true;
  } finally {
    loading.value = false;
  }
}

export function useProductCategories() {
  onMounted(load);
  return {
    categories,
    categoriesLoading: loading,
    categoriesFailed: failed,
    loadCategories: load,
  };
}
