export type Book = { id: string; title: string; author: string };
export type Page = { id: string; position: number; image: string; side: string; text: string; approved: number; status: string; error: string | null; audio: string[] };
export async function request<T>(base: string, path: string, method = 'GET', body?: unknown, timeoutMs = 30000): Promise<T> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const form = body instanceof FormData;
    const response = await fetch(base + path, { method, signal: controller.signal,
      headers: body && !form ? { 'Content-Type': 'application/json' } : undefined,
      body: body ? (form ? body : JSON.stringify(body)) as BodyInit : undefined });
    if (!response.ok) { const data = await response.json().catch(() => ({})); throw new Error(typeof data.detail === 'string' ? data.detail : `Error HTTP ${response.status}`); }
    return await response.json();
  } catch (error) {
    if (error instanceof Error && (error.name === 'AbortError' || error.message === 'Network request failed'))
      throw new Error('No se pudo conectar. Comprueba la IP, el Wi-Fi y que el backend esté encendido.');
    throw error;
  } finally { clearTimeout(timer); }
}
