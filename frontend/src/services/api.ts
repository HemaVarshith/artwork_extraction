import axios from "axios";
import type {
  WebsiteApiStatus,
  WebsiteArtwork,
  WebsiteComparisonResponse,
  WebsiteConnectionTestResponse,
  WebsiteFetchResponse,
} from "../types";

export const api = axios.create({
  baseURL: import.meta.env.VITE_API_URL || "http://127.0.0.1:8000/api",
  timeout: 900000,
});

export const mediaUrl = (path: string | null) => {
  if (!path) return "";
  if (path.startsWith("http")) return path;

  const base = import.meta.env.VITE_MEDIA_URL || "http://127.0.0.1:8000";
  const cacheKey = path.split("/").pop() || "image";

  // Generated filenames change when the extracted image changes. Using the
  // filename as a cache key prevents stale 404 responses from being reused.
  return `${base}${path}?v=${encodeURIComponent(cacheKey)}`;
};

export async function getWebsiteApiStatus(): Promise<WebsiteApiStatus> {
  const response = await api.get<WebsiteApiStatus>("/website-api/status");
  return response.data;
}

export async function testWebsiteApiConnection(payload?: {
  event_id?: string;
  venue_id?: string;
}): Promise<WebsiteConnectionTestResponse> {
  const response = await api.post<WebsiteConnectionTestResponse>(
    "/website-api/test-connection",
    {
      event_id: payload?.event_id?.trim() || undefined,
      venue_id: payload?.venue_id?.trim() || undefined,
    },
  );
  return response.data;
}

export async function fetchWebsiteArtworks(payload: {
  event_id?: string;
  venue_id?: string;
  limit?: number;
  offset?: number;
}): Promise<WebsiteFetchResponse> {
  const response = await api.post<WebsiteFetchResponse>(
    "/website-api/fetch-artworks",
    {
      event_id: payload.event_id?.trim() || undefined,
      venue_id: payload.venue_id?.trim() || undefined,
      limit: payload.limit,
      offset: payload.offset ?? 0,
    },
  );
  return response.data;
}

export async function compareArtworksWithWebsite(
  pdfId: string,
  payload: {
    event_id?: string;
    venue_id?: string;
    limit?: number;
    offset?: number;
    website_artworks?: WebsiteArtwork[];
  },
): Promise<WebsiteComparisonResponse> {
  const response = await api.post<WebsiteComparisonResponse>(
    `/artworks/${pdfId}/compare-website`,
    payload,
  );
  return response.data;
}