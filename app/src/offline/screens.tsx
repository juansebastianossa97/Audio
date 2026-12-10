import React, {
  useCallback,
  useEffect,
  useEffectEvent,
  useState,
  useSyncExternalStore,
} from "react";
import {
  Alert,
  FlatList,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  View,
} from "react-native";
import { Host, Button, Slider } from "@expo/ui";
import { router, Stack } from "expo-router";
import AsyncStorage from "@react-native-async-storage/async-storage";
import {
  connect,
  download,
  Server,
  syncAll,
  resolveConflict,
  cancelDownload,
} from "./network";
import { hydrate, snapshot, subscribe, removeDownload } from "./storage";
import { usePlayback } from "./player";
import { LocalBook, positionAt } from "./model";
const pink = "#ff53b1";
export const styles = StyleSheet.create({
  screen: { flex: 1, backgroundColor: "#11101a" },
  content: { padding: 20, gap: 18, paddingBottom: 50 },
  title: { fontSize: 32, fontWeight: "700", color: "#faf4ff" },
  subtitle: { fontSize: 16, color: "#bcb3ca", lineHeight: 23 },
  card: { padding: 20, borderRadius: 20, backgroundColor: "#211b2d", gap: 12 },
  heading: { fontSize: 21, fontWeight: "600", color: "#fff" },
  small: { fontSize: 13, color: "#bcb3ca" },
  error: { color: "#ffacbd" },
  row: { flexDirection: "row", gap: 8, flexWrap: "wrap", alignItems: "center" },
  input: {
    backgroundColor: "#211b2d",
    color: "#fff",
    padding: 16,
    borderRadius: 12,
    fontSize: 17,
  },
  progress: {
    height: 4,
    borderRadius: 2,
    backgroundColor: "#483850",
    overflow: "hidden",
  },
  fill: { height: 4, backgroundColor: pink },
});
function Action({
  label,
  onPress,
  disabled = false,
}: {
  label: string;
  onPress: () => void;
  disabled?: boolean;
}) {
  return (
    <Host matchContents>
      <Button
        label={label}
        onPress={onPress}
        disabled={disabled}
        variant="outlined"
      />
    </Host>
  );
}
const report = (e: unknown) => Alert.alert("AudioLibro", String(e));
export function clock(seconds: number) {
  const s = Math.max(0, Math.floor(seconds));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}
export function LibraryScreen() {
  const records = useSyncExternalStore(subscribe, snapshot, snapshot),
    player = usePlayback();
  const [ready, setReady] = useState(false),
    [server, setServer] = useState<Server>(),
    [message, setMessage] = useState("Tus descargas funcionan sin conexión."),
    [filter, setFilter] = useState("Todos"),
    [busy, setBusy] = useState<string>();
  useEffect(() => {
    void hydrate()
      .then(() => setReady(true))
      .catch(report);
  }, []);
  const refresh = useCallback(async () => {
    try {
      const base = await AsyncStorage.getItem("server");
      if (!base) {
        setMessage("Conecta tu Mac para descargar el primer libro.");
        return;
      }
      const s = await connect(base);
      setServer(s);
      await syncAll(s, player.id);
      setMessage(
        snapshot().some((b) => b.serverId === s.id && b.conflict)
          ? "Conectado al Mac · hay posiciones por resolver"
          : snapshot().some((b) => b.serverId === s.id && b.dirty)
            ? "Conectado al Mac · guardando los últimos cambios"
            : "Conectado al Mac · progreso sincronizado",
      );
    } catch {
      setMessage("Sin conexión al Mac · puedes escuchar tus descargas.");
    }
  }, [player.id]);
  useEffect(() => {
    if (!ready) return;
    const initial = setTimeout(() => void refresh(), 0);
    const timer = setInterval(() => void refresh(), 20000);
    return () => {
      clearTimeout(initial);
      clearInterval(timer);
    };
  }, [ready, refresh]);
  async function get(bookId: string, narrationId?: string) {
    if (!server) {
      report("Conecta tu Mac desde Ajustes.");
      return;
    }
    setBusy(bookId);
    try {
      await download(server, bookId, narrationId);
    } catch (e) {
      report(e);
    } finally {
      setBusy(undefined);
    }
  }
  async function play(r: LocalBook) {
    try {
      await player.open(r.id);
      router.push("/player");
    } catch (e) {
      report(e);
    }
  }
  function remove(r: LocalBook) {
    Alert.alert(
      "Eliminar descarga",
      "El libro y su audio seguirán guardados en el Mac.",
      [
        { text: "Cancelar", style: "cancel" },
        {
          text: "Eliminar",
          style: "destructive",
          onPress: () => {
            void (async () => {
              if (player.id === r.id) await player.close();
              await removeDownload(r.id);
            })().catch(report);
          },
        },
      ],
    );
  }
  function conflict(r: LocalBook) {
    if (!server) return;
    const remote = r.conflict?.remote.progress;
    Alert.alert(
      "Elige dónde continuar",
      `iPhone: ${clock(r.position.seconds)}, página ${r.position.page ?? "—"}\nMac: ${clock(remote?.position_seconds ?? 0)}, página ${remote?.page_number ?? "—"}\nSe conservará un registro de ambas posiciones.`,
      [
        { text: "Después", style: "cancel" },
        ...(["local", "remote"] as const).map((choice) => ({
          text: choice === "local" ? "Usar iPhone" : "Usar Mac",
          onPress: () => {
            void (async () => {
              if (player.id === r.id) await player.pause();
              await resolveConflict(server, r.id, choice);
              if (player.id === r.id) {
                const updated = snapshot().find((b) => b.id === r.id);
                if (updated) await player.seek(updated.position.seconds);
              }
            })().catch(report);
          },
        })),
      ],
    );
  }
  const visible = records.filter(
    (r) =>
      r.download !== "removed" &&
      (filter === "Todos" ||
        (filter === "Descargados" && r.download === "ready") ||
        (filter === "En progreso" && r.position.state === "in_progress") ||
        (filter === "Terminados" && r.position.state === "finished")),
  );
  return (
    <View style={styles.screen}>
      <Stack.Screen options={{ title: "AudioLibro" }} />
      <FlatList
        data={visible}
        keyExtractor={(r) => r.id}
        contentContainerStyle={styles.content}
        ListHeaderComponent={
          <View style={{ gap: 16 }}>
            <Text style={styles.title}>Tu biblioteca</Text>
            <Text style={styles.subtitle}>{message}</Text>
            <View style={styles.row}>
              <Action
                label="Ajustes"
                onPress={() => router.push("/settings")}
              />
              <Action
                label="Sincronizar"
                onPress={() => {
                  void player.save().then(refresh);
                }}
              />
            </View>
            <View style={styles.row}>
              {["Todos", "Descargados", "En progreso", "Terminados"].map(
                (f) => (
                  <Action
                    key={f}
                    label={(filter === f ? "• " : "") + f}
                    onPress={() => setFilter(f)}
                  />
                ),
              )}
            </View>
            {!ready && <Text style={styles.small}>Abriendo biblioteca…</Text>}
          </View>
        }
        renderItem={({ item: r }) => (
          <View style={styles.card}>
            <Text style={styles.heading}>{r.title}</Text>
            {!!r.author && <Text style={styles.small}>{r.author}</Text>}
            <Text style={styles.small}>
              {r.position.state === "finished"
                ? "Terminado"
                : r.position.state === "not_started"
                  ? "Sin comenzar"
                  : `Continuar escuchando — Página ${r.position.page ?? "—"}`}{" "}
              · {clock(r.position.seconds)} / {clock(r.duration)}
            </Text>
            <View style={styles.progress}>
              <View
                style={[
                  styles.fill,
                  {
                    width: `${Math.min(100, (100 * r.position.seconds) / r.duration)}%`,
                  },
                ]}
              />
            </View>
            {r.download === "ready" ? (
              <View style={styles.row}>
                <Action label="Escuchar" onPress={() => void play(r)} />
                <Action label="Eliminar descarga" onPress={() => remove(r)} />
              </View>
            ) : r.download === "downloading" || r.download === "verifying" ? (
              <>
                <Text style={styles.small}>
                  {r.download === "verifying"
                    ? "Verificando archivo…"
                    : `Descargando ${Math.round(r.fraction * 100)}%`}
                </Text>
                <Action label="Cancelar" onPress={() => cancelDownload(r.id)} />
              </>
            ) : (
              <>
                <Text style={styles.error}>{r.error}</Text>
                <Action
                  label="Reintentar descarga"
                  disabled={!!busy}
                  onPress={() => void get(r.bookId, r.narrationId)}
                />
              </>
            )}
            {r.dirty && (
              <Text style={styles.small}>
                Progreso guardado en el iPhone · pendiente de sincronizar
              </Text>
            )}
            {r.conflict && (
              <Action
                label="Resolver dos posiciones"
                onPress={() => conflict(r)}
              />
            )}
          </View>
        )}
        ItemSeparatorComponent={() => <View style={{ height: 14 }} />}
        ListEmptyComponent={
          <Text style={styles.subtitle}>
            {ready ? "Todavía no hay libros en esta sección." : ""}
          </Text>
        }
        ListFooterComponent={
          filter === "Todos" ? (
            <View style={{ gap: 16, marginTop: 24 }}>
              <Text style={styles.heading}>En tu Mac</Text>
              {server?.books.map((b) => (
                <View key={b.id} style={styles.card}>
                  <Text style={styles.heading}>{b.title}</Text>
                  <Text style={styles.small}>
                    {b.author || "Autor sin indicar"} · {b.page_count} páginas
                  </Text>
                  <Action
                    label={
                      busy === b.id
                        ? "Preparando y descargando…"
                        : "Descargar narración activa"
                    }
                    disabled={!!busy}
                    onPress={() => void get(b.id)}
                  />
                </View>
              ))}
            </View>
          ) : null
        }
      />
    </View>
  );
}
export function PlayerScreen() {
  const p = usePlayback();
  const [slider, setSlider] = useState<number>();
  const saveOnLeave = useEffectEvent(() => { void p.save().catch(report); });
  useEffect(() => () => saveOnLeave(), []);
  if (!p.manifest)
    return (
      <View style={[styles.screen, styles.content]}>
        <Text style={styles.subtitle}>
          Elige un libro descargado en tu biblioteca.
        </Text>
      </View>
    );
  const m = p.manifest,
    position = positionAt(m, p.time);
  return (
    <ScrollView style={styles.screen} contentContainerStyle={styles.content}>
      <Stack.Screen options={{ title: "Escuchar" }} />
      <Text style={styles.small}>GUARDADO EN EL IPHONE · SIN CONEXIÓN</Text>
      <View style={[styles.card, { paddingVertical: 48 }]}>
        <Text style={styles.title}>{m.title}</Text>
        <Text style={styles.subtitle}>{m.author}</Text>
      </View>
      <Text style={styles.heading}>Página {position.page ?? "—"}</Text>
      <Text style={styles.subtitle}>
        {clock(p.time)} / {clock(m.duration)}
      </Text>
      <Host matchContents>
        <Slider
          value={slider ?? p.time}
          min={0}
          max={m.duration}
          onValueChange={setSlider}
        />
      </Host>
      {slider !== undefined && (
        <Action
          label={`Ir a ${clock(slider)}`}
          onPress={() => {
            void p
              .seek(slider)
              .then(() => setSlider(undefined))
              .catch(report);
          }}
        />
      )}
      <View style={styles.row}>
        <Action
          label="−15 s"
          onPress={() => void p.seek(p.time - 15).catch(report)}
        />
        <Action
          label={p.playing ? "Pausar" : "Reproducir"}
          onPress={() => {
            if (p.playing) void p.pause().catch(report);
            else p.resume();
          }}
        />
        <Action
          label="+15 s"
          onPress={() => void p.seek(p.time + 15).catch(report)}
        />
      </View>
      {!!p.error && <Text style={styles.error}>{p.error}</Text>}
      {m.chapters.length > 0 && <Text style={styles.heading}>Capítulos</Text>}
      {m.chapters.map((c) => (
        <Action
          key={c.id}
          label={`${c.title} · ${clock(c.start)}`}
          onPress={() => void p.seek(c.start).catch(report)}
        />
      ))}
      <Text style={styles.small}>
        El avance se guarda cada cinco segundos y al pausar. Puedes volver a la
        biblioteca mientras escuchas.
      </Text>
    </ScrollView>
  );
}
export function SettingsScreen() {
  const [base, setBase] = useState("http://"),
    [busy, setBusy] = useState(false);
  const p = usePlayback();
  useEffect(() => {
    void AsyncStorage.getItem("server").then((s) => {
      if (s) setBase(s);
    });
  }, []);
  return (
    <ScrollView style={styles.screen} contentContainerStyle={styles.content}>
      <Stack.Screen options={{ title: "Ajustes" }} />
      <Text style={styles.heading}>Tu Mac</Text>
      <Text style={styles.subtitle}>
        Conecta ambos dispositivos al mismo Wi-Fi. Escribe la IP local del Mac y
        el puerto 8001.
      </Text>
      <TextInput
        style={styles.input}
        value={base}
        onChangeText={setBase}
        autoCapitalize="none"
        autoCorrect={false}
        keyboardType="url"
        accessibilityLabel="Dirección del Mac"
        placeholder="http://192.168.1.20:8001"
        placeholderTextColor="#9d90aa"
      />
      <Action
        label={busy ? "Conectando…" : "Guardar y conectar"}
        disabled={busy}
        onPress={() => {
          setBusy(true);
          void connect(base)
            .then(() =>
              Alert.alert(
                "Mac conectado",
                "Vuelve a la biblioteca para descargar tus libros.",
              ),
            )
            .catch(report)
            .finally(() => setBusy(false));
        }}
      />
      <Text style={styles.heading}>Crear y preparar libros</Text>
      <Text style={styles.subtitle}>
        La web del Mac mantiene PDF, fotografías, revisión de texto y generación
        con Dora. Las herramientas móviles anteriores y sus descargas siguen
        disponibles.
      </Text>
      <Action
        label="Abrir herramientas anteriores"
        onPress={() => {
          void p.pause().then(() => router.push("/tools"));
        }}
      />
    </ScrollView>
  );
}
