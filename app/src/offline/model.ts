export type Mark = {
  id: string;
  page_id: string;
  page_number: number;
  logical_key: string;
  start: number;
  end: number;
};
export type Chapter = {
  id: string;
  title: string;
  start: number;
  end: number;
  first_page: number;
  last_page: number;
};
export type Manifest = {
  schema_version: 1;
  server_id: string;
  book_id: string;
  narration_id: string;
  manifest_id: string;
  title: string;
  author: string;
  duration: number;
  first_page: number;
  last_page: number;
  fragments: Mark[];
  pages: { page_id: string; page_number: number; start: number; end: number }[];
  chapters: Chapter[];
  audio: {
    export_id: string;
    url: string;
    size: number;
    md5: string;
    format: "m4a";
  };
};
export type Position = {
  seconds: number;
  state: "not_started" | "in_progress" | "finished";
  page: number | null;
  chapter: string | null;
  updatedAt: string | null;
};
export type Remote = {
  book_id: string;
  narration_id: string;
  revision: number;
  progress: null | {
    position_seconds: number;
    page_number: number;
    status: "in_progress" | "finished";
    updated_at: string;
  };
};
export type SyncPayload = {
  device_id: string;
  change_id: string;
  base_revision: number;
  position_seconds: number;
  state: "in_progress" | "finished";
  local_updated_at: string;
};
export type SyncResult = {
  status: "accepted" | "conflict";
  remote: Remote;
  conflict_id?: string;
  local?: SyncPayload;
};
export type LocalBook = {
  id: string;
  serverId: string;
  bookId: string;
  narrationId: string;
  title: string;
  author: string;
  filename: string;
  manifestFilename: string;
  duration: number;
  size: number;
  md5: string;
  download: "downloading" | "verifying" | "ready" | "error" | "removed";
  fraction: number;
  error?: string;
  position: Position;
  localVersion: number;
  serverRevision: number;
  dirty: boolean;
  pending?: { payload: SyncPayload; version: number };
  conflict?: SyncResult;
  resolution?: {
    conflictId: string;
    version: number;
    payload: {
      device_id: string;
      change_id: string;
      choice: "local" | "remote";
      expected_revision: number;
    };
  };
  conflictHistory?: string[];
};
export function validateManifest(m: Manifest): Manifest {
  if (
    m.schema_version !== 1 ||
    !/^[a-f0-9]{32}$/.test(m.server_id) ||
    !/^[a-f0-9]{64}$/.test(m.narration_id) ||
    !/^[a-f0-9]{64}$/.test(m.manifest_id)
  )
    throw new Error("Manifiesto incompatible.");
  if (
    !Number.isFinite(m.duration) ||
    m.duration <= 0 ||
    !Number.isSafeInteger(m.audio.size) ||
    m.audio.size <= 0 ||
    !/^[a-f0-9]{32}$/.test(m.audio.md5)
  )
    throw new Error("Información de audio inválida.");
  if (!/^\/files\/exports\/[a-f0-9]{64}\.m4a$/.test(m.audio.url))
    throw new Error("Ruta de descarga inválida.");
  let previous = 0;
  if (!m.fragments.length)
    throw new Error("Faltan las marcas de reproducción.");
  for (const f of m.fragments) {
    if (
      !Number.isFinite(f.start) ||
      !Number.isFinite(f.end) ||
      Math.abs(f.start - previous) > 0.002 ||
      f.end <= f.start
    )
      throw new Error("Marcas de audio inválidas.");
    previous = f.end;
  }
  if (Math.abs(previous - m.duration) > 0.01)
    throw new Error("La duración no coincide con las marcas.");
  for (const c of m.chapters)
    if (
      !Number.isFinite(c.start) ||
      !Number.isFinite(c.end) ||
      c.start < 0 ||
      c.end > m.duration + 0.01 ||
      c.end <= c.start
    )
      throw new Error("Capítulo inválido.");
  return m;
}
export function positionAt(
  m: Manifest,
  seconds: number,
  state: Position["state"] = "in_progress",
): Position {
  const t = Math.max(
    0,
    Math.min(m.duration, Number.isFinite(seconds) ? seconds : 0),
  );
  const f =
    m.fragments.find((f) => t >= f.start && t < f.end) ||
    (t === m.duration ? m.fragments[m.fragments.length - 1] : undefined);
  const c =
    m.chapters.find((c) => t >= c.start && t < c.end) ||
    (t === m.duration
      ? m.chapters.find((c) => c.end === m.duration)
      : undefined);
  return {
    seconds: t,
    state,
    page: f?.page_number ?? null,
    chapter: c?.id ?? null,
    updatedAt: new Date().toISOString(),
  };
}
export function remotePosition(m: Manifest, r: Remote): Position {
  return r.progress
    ? {
        ...positionAt(m, r.progress.position_seconds, r.progress.status),
        updatedAt: r.progress.updated_at,
      }
    : {
        seconds: 0,
        state: "not_started",
        page: null,
        chapter: null,
        updatedAt: null,
      };
}
export function recordId(m: Manifest) {
  return m.server_id + "-" + m.narration_id;
}
export function checkFile(
  size: number,
  md5: string | null,
  expected: { size: number; md5: string },
) {
  if (
    size !== expected.size ||
    md5?.toLowerCase() !== expected.md5.toLowerCase()
  )
    throw new Error(
      "El archivo está incompleto o dañado. Reintenta la descarga.",
    );
}
export function acknowledge(
  record: LocalBook,
  result: SyncResult,
  version: number,
  manifest: Manifest,
): LocalBook {
  if (
    result.remote.narration_id !== record.narrationId ||
    result.remote.book_id !== record.bookId
  )
    throw new Error("Respuesta de otra narración.");
  if (result.status === "conflict") return { ...record, conflict: result };
  const same = record.localVersion === version;
  return {
    ...record,
    serverRevision: result.remote.revision,
    pending: undefined,
    conflict: undefined,
    resolution: undefined,
    dirty: !same,
    position: same ? remotePosition(manifest, result.remote) : record.position,
  };
}
