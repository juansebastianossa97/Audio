const test = require("node:test");
const assert = require("node:assert/strict");
const ts = require("typescript");
const fs = require("node:fs");
const Module = require("node:module");
const file = require("node:path").resolve(__dirname, "src/offline/model.ts");
const mod = new Module(file, module);
mod._compile(
  ts.transpileModule(fs.readFileSync(file, "utf8"), {
    compilerOptions: { module: ts.ModuleKind.CommonJS },
  }).outputText,
  file,
);
const { positionAt, checkFile, acknowledge, validateManifest } = mod.exports;
const m = {
  schema_version: 1,
  server_id: "a".repeat(32),
  narration_id: "b".repeat(64),
  manifest_id: "c".repeat(64),
  book_id: "book",
  duration: 30,
  chapters: [],
  fragments: [
    { start: 0, end: 10, page_number: 1 },
    { start: 10, end: 30, page_number: 2 },
  ],
  audio: {
    size: 100,
    md5: "d".repeat(32),
    url: "/files/exports/" + "e".repeat(64) + ".m4a",
  },
};
test("fractional position, boundaries, backwards and no invented chapters", () => {
  assert.equal(positionAt(m, 10).page, 2);
  assert.equal(positionAt(m, 30).page, 2);
  assert.equal(positionAt(m, 3.123).seconds, 3.123);
  assert.equal(positionAt(m, 3.123).chapter, null);
  assert.equal(positionAt(m, -2).seconds, 0);
});
test("reject incomplete files and broken timelines", () => {
  assert.throws(() => checkFile(99, m.audio.md5, m.audio));
  assert.throws(() => checkFile(100, "bad", m.audio));
  checkFile(100, m.audio.md5, m.audio);
  assert.equal(validateManifest(m), m);
  assert.throws(() => validateManifest({ ...m, duration: 31 }));
});
test("late acknowledgment retains newer local progress, including deliberate rewind", () => {
  const local = {
    bookId: "book",
    narrationId: m.narration_id,
    localVersion: 3,
    position: positionAt(m, 2),
    dirty: true,
  };
  const result = {
    status: "accepted",
    remote: {
      book_id: "book",
      narration_id: m.narration_id,
      revision: 8,
      progress: {
        position_seconds: 20,
        status: "in_progress",
        updated_at: "now",
      },
    },
  };
  const next = acknowledge(local, result, 2, m);
  assert.equal(next.position.seconds, 2);
  assert.equal(next.dirty, true);
  assert.equal(next.serverRevision, 8);
  assert.equal(acknowledge(local, result, 3, m).position.seconds, 20);
  assert.throws(() =>
    acknowledge(
      local,
      { ...result, remote: { ...result.remote, narration_id: "wrong" } },
      3,
      m,
    ),
  );
});
test("conflict preserves both positions", () => {
  const local = {
    bookId: "book",
    narrationId: m.narration_id,
    localVersion: 3,
    position: positionAt(m, 2),
    dirty: true,
  };
  const result = {
    status: "conflict",
    conflict_id: "conflict",
    remote: {
      book_id: "book",
      narration_id: m.narration_id,
      revision: 8,
      progress: { position_seconds: 20 },
    },
  };
  const next = acknowledge(local, result, 3, m);
  assert.equal(next.position.seconds, 2);
  assert.equal(next.conflict.remote.progress.position_seconds, 20);
  assert.equal(next.dirty, true);
});
const disk = new Map(),
  metadata = new Map();
class Directory {
  constructor(...parts) {
    this.uri = parts.map((p) => p.uri || p).join("/");
  }
  create() {}
}
class File {
  constructor(...parts) {
    this.uri = parts.map((p) => p.uri || p).join("/");
  }
  get exists() {
    return disk.has(this.uri);
  }
  get size() {
    return Buffer.byteLength(disk.get(this.uri) || "");
  }
  write(s) {
    disk.set(this.uri, s);
  }
  async text() {
    return disk.get(this.uri);
  }
  delete() {
    disk.delete(this.uri);
  }
  move(to) {
    disk.set(to.uri, disk.get(this.uri));
    disk.delete(this.uri);
    this.uri = to.uri;
  }
}
const asyncStorage = {
  getAllKeys: async () => [...metadata.keys()],
  multiGet: async (keys) => keys.map((k) => [k, metadata.get(k)]),
  setItem: async (k, v) => metadata.set(k, v),
};
function loadStorage() {
  const filename = require("node:path").resolve(
    __dirname,
    "src/offline/storage.ts",
  );
  const moduleInstance = new Module(filename, module);
  moduleInstance.require = (name) =>
    name === "@react-native-async-storage/async-storage"
      ? asyncStorage
      : name === "expo-file-system"
        ? { File, Directory, Paths: { document: "documents" } }
        : mod.exports;
  moduleInstance._compile(
    ts.transpileModule(fs.readFileSync(filename, "utf8"), {
      compilerOptions: { module: ts.ModuleKind.CommonJS },
    }).outputText,
    filename,
  );
  return moduleInstance.exports;
}
test("persistent metadata survives module restart; deletion keeps progress; interrupted download becomes retryable", async () => {
  const storage = loadStorage();
  await storage.hydrate();
  const r = {
    id: "test",
    serverId: m.server_id,
    narrationId: m.narration_id,
    bookId: "book",
    filename: "test.m4a",
    manifestFilename: "test.json",
    size: 3,
    download: "ready",
    position: positionAt(m, 0),
    localVersion: 0,
    dirty: false,
  };
  storage.audioFile(r).write("abc");
  storage.writeManifest(r, m);
  await storage.mutate(r.id, () => r);
  await storage.savePosition(r.id, positionAt(m, 12.345));
  const restarted = loadStorage();
  await restarted.hydrate();
  assert.equal(restarted.getRecord("test").position.seconds, 12.345);
  assert.equal(restarted.getRecord("test").download, "ready");
  assert.equal(restarted.audioFile(r).exists, true);
  await restarted.removeDownload("test");
  assert.equal(restarted.audioFile(r).exists, false);
  assert.equal(restarted.getRecord("test").position.seconds, 12.345);
  assert.equal(restarted.manifestFile(r).exists, true);
  await restarted.mutate("broken", () => ({
    ...r,
    id: "broken",
    download: "downloading",
  }));
  const interrupted = loadStorage();
  await interrupted.hydrate();
  assert.equal(interrupted.getRecord("broken").download, "error");
});
test("successful native-style move preserves final audio and deduplicates the next download", async () => {
  const storage = loadStorage();
  await storage.hydrate();
  let transfers = 0;
  const manifest = {
    ...m,
    audio: {
      ...m.audio,
      size: 3,
      md5: require("node:crypto").createHash("md5").update("abc").digest("hex"),
    },
  };
  Object.defineProperty(File.prototype, "md5", {
    get() {
      return require("node:crypto")
        .createHash("md5")
        .update(disk.get(this.uri) || "")
        .digest("hex");
    },
  });
  File.downloadFileAsync = async (url, file, options) => {
    transfers++;
    file.write("abc");
    options.onProgress({ bytesWritten: 3, totalBytes: 3 });
    return file;
  };
  const filename = require("node:path").resolve(
    __dirname,
    "src/offline/network.ts",
  );
  const networkModule = new Module(filename, module);
  networkModule.require = (name) =>
    name === "@react-native-async-storage/async-storage"
      ? asyncStorage
      : name === "expo-file-system"
        ? { File }
        : name === "expo-crypto"
          ? { randomUUID: require("node:crypto").randomUUID }
          : name === "../api"
            ? {
                request: async () => ({
                  status: "ready",
                  manifest,
                  sync: {
                    revision: 0,
                    book_id: "book",
                    narration_id: m.narration_id,
                    progress: null,
                  },
                }),
              }
            : name === "./storage"
              ? storage
              : mod.exports;
  networkModule._compile(
    ts.transpileModule(fs.readFileSync(filename, "utf8"), {
      compilerOptions: { module: ts.ModuleKind.CommonJS },
    }).outputText,
    filename,
  );
  const server = { id: m.server_id, base: "http://mac:8001" };
  await networkModule.exports.download(server, "book");
  const record = storage.getRecord(mod.exports.recordId(manifest));
  assert.equal(record.download, "ready");
  assert.equal(storage.audioFile(record).exists, true);
  assert.equal(storage.audioFile(record).size, 3);
  await networkModule.exports.download(server, "book");
  assert.equal(transfers, 1);
  assert.equal(storage.audioFile(record).exists, true);
});
