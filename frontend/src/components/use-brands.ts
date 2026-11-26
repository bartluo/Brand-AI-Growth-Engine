"use client";

import { useEffect, useState } from "react";
import { apiFetch } from "@/lib/api";

export type Brand = { id: string; name: string };

export function useBrands() {
  const [brands, setBrands] = useState<Brand[]>([]);
  const [brandId, setBrandId] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const load = () => {
    setLoading(true);
    apiFetch<{ items: Brand[] }>("/api/v1/brands?page_size=100")
      .then((data) => {
        setBrands(data.items);
        setBrandId((prev) => prev || data.items[0]?.id || "");
      })
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false));
  };

  useEffect(load, []);
  return { brands, brandId, setBrandId, loading, error, reload: load };
}
