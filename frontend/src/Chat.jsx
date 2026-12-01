import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import ReactMarkdown from "react-markdown";
import "katex/dist/katex.min.css";
import { mathDelimiters, narrowColumns, rehypePlugins, remarkPlugins } from "./markdown";
import Memory from "./Memory";
import Settings from "./Settings";
import Usage from "./Usage";
import VoiceMode from "./VoiceMode";
import { unlockMic, unlockSpeech, voiceInputSupported } from "./speech";
import { useTheme } from "./theme";

const mobile = window.matchMedia("(max-width: 768px)");

const MenuIcon = () => (
  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round">
    <path d="M4 6h16M4 12h16M4 18h16" />
  </svg>
);
const PlusIcon = () => (
  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round">
    <path d="M12 5v14M5 12h14" />
  </svg>
);
const SunIcon = () => (
  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round">
    <circle cx="12" cy="12" r="4" />
    <path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4" />
  </svg>
);
const PencilIcon = () => (
  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
    <path d="M12 20h9" />
    <path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z" />
  </svg>
);

// react-markdown passes its syntax-tree `node` to custom components; keep it off the DOM element
function domProps(props) {
  const rest = { ...props };
  delete rest.node;
  return rest;
}
const markdownComponents = {
  // Wide tables scroll sideways instead of squashing the bubble on phones
  table: ({ node, ...props }) => (
    <div className="table-wrap">
      <table {...props} className={narrowColumns(node) || undefined} />
    </div>
  ),
  a: (props) => <a {...domProps(props)} target="_blank" rel="noopener noreferrer" />,
};

const MicIcon = () => (
  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
    <rect x="9" y="3" width="6" height="11" rx="3" />
    <path d="M5 11a7 7 0 0 0 14 0M12 18v3" />
  </svg>
);
const ClockIcon = () => (
  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
    <circle cx="12" cy="12" r="9" />
    <path d="M12 7v5l3 2" />
  </svg>
);
const MemoryIcon = () => (
  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
    <path d="M6 3h12v18l-6-4-6 4z" />
  </svg>
);
const ToolIcon = () => (
  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
    <path d="M14.7 6.3a4 4 0 0 0-5.4 5.4L3 18v3h3l6.3-6.3a4 4 0 0 0 5.4-5.4l-2.5 2.5-2.4-.6-.6-2.4z" />
  </svg>
);
const CloudIcon = () => (
  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
    <path d="M17.5 19a4.5 4.5 0 1 0-1.4-8.8A6 6 0 0 0 4.5 12 3.5 3.5 0 0 0 6 19z" />
  </svg>
);
const GlobeIcon = () => (
  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
    <circle cx="12" cy="12" r="9" />
    <path d="M3 12h18M12 3a14 14 0 0 1 0 18M12 3a14 14 0 0 0 0 18" />
  </svg>
);
const ServerIcon = () => (
  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
    <rect x="3" y="4" width="18" height="7" rx="2" />
    <rect x="3" y="13" width="18" height="7" rx="2" />
    <path d="M7 7.5h.01M7 16.5h.01" />
  </svg>
);
const BellIcon = () => (
  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
    <path d="M6 8a6 6 0 0 1 12 0c0 7 3 9 3 9H3s3-2 3-9" />
    <path d="M10.3 21a1.94 1.94 0 0 0 3.4 0" />
  </svg>
);
const PaperclipIcon = () => (
  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
    <path d="M21 11.5l-8.6 8.6a5.5 5.5 0 0 1-7.8-7.8l8.6-8.6a3.7 3.7 0 0 1 5.2 5.2l-8.6 8.6a1.8 1.8 0 0 1-2.6-2.6l7.9-7.9" />
  </svg>
);
const FileIcon = () => (
  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
    <path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z" />
    <path d="M14 3v5h5" />
  </svg>
);

// File types the server can read (backend app/services/extract.py)
const ATTACH_TYPES = ".txt,.md,.markdown,.srt,.vtt,.log,.csv,.tsv,.pdf,.xlsx,.xlsm";
const LONG_TEXT = 1500; // user messages longer than this are collapsed

function formatChars(n) {
  return n < 1000 ? `${n} characters` : `${Math.round(n / 1000)}K characters`;
}

// A long pasted message is collapsed to its start, with a toggle to show all of it
function LongText({ text }) {
  const [open, setOpen] = useState(false);
  if (text.length <= LONG_TEXT) return text;
  return (
    <>
      {open ? text : `${text.slice(0, LONG_TEXT).trimEnd()}…`}
      <button type="button" className="show-all" onClick={() => setOpen(!open)}>
        {open ? "Show less" : `Show all (${formatChars(text.length)})`}
      </button>
    </>
  );
}

// Progress of a long-input job (backend app/services/jobs.py) under its reply
function JobProgress({ job, onCancel, onRetry }) {
  if (job.status === "queued" || job.status === "running") {
    const label = job.status === "queued" ? "Waiting to start…"
      : job.done >= job.total ? "Writing the answer…"
      : job.total > 1 ? `Reading part ${job.done + 1} of ${job.total}…` : "Reading…";
    return (
      <div className="job-progress">
        <span className="spinner" aria-hidden="true" />
        <span>{label}</span>
        {job.total > 1 && <progress max={job.total} value={job.done} />}
        <button type="button" onClick={onCancel}>Cancel</button>
      </div>
    );
  }
  if (job.status === "failed") {
    return (
      <div className="job-progress failed">
        <span>Stopped at part {Math.min(job.done + 1, job.total)} of {job.total}</span>
        <button type="button" onClick={onRetry}>Retry</button>
      </div>
    );
  }
  return null;
}

const TOOL_ICONS = {
  get_current_time: ClockIcon,
  remember: MemoryIcon,
  forget: MemoryIcon,
  get_weather: CloudIcon,
  web_search: GlobeIcon,
  homelab_stats: ServerIcon,
  remind_me: BellIcon,
  list_reminders: BellIcon,
  cancel_reminder: BellIcon,
  create_pdf: FileIcon,
};

const DownloadIcon = () => (
  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
    <path d="M12 4v11M7 10l5 5 5-5M5 20h14" />
  </svg>
);

// Phones and tablets that can hand a file to the share sheet (iOS: "Save to Files", Print, AirDrop).
// There, <a download> only opens a PDF preview, which in the installed app has no way to save it.
const shareFiles =
  typeof navigator !== "undefined" &&
  typeof navigator.canShare === "function" &&
  window.matchMedia?.("(pointer: coarse)").matches &&
  (() => {
    try {
      return navigator.canShare({ files: [new File(["x"], "x.pdf", { type: "application/pdf" })] });
    } catch {
      return false;
    }
  })();

// A file the assistant made (create_pdf). On desktops it's a plain download link; on phones the file
// is fetched ahead of time, so the tap can open the share sheet at once (iOS only allows that from the
// tap itself, not after waiting for a download).
function DownloadChip({ url, summary, Icon }) {
  const file = useRef(null);
  const name = summary.replace(/\s*\(\d+ pages?\)$/, "") || "Document.pdf";

  useEffect(() => {
    if (!shareFiles) return;
    let live = true;
    fetch(url)
      .then((res) => (res.ok ? res.blob() : null))
      .then((blob) => {
        if (live && blob) file.current = new File([blob], name, { type: blob.type || "application/pdf" });
      })
      .catch(() => {});
    return () => {
      live = false;
    };
  }, [url, name]);

  const onClick = (e) => {
    if (!shareFiles || !file.current) return; // not ready, or a desktop: the link downloads it
    e.preventDefault();
    // Only the file: iOS saves a title or text as a second item (a .txt next to the PDF)
    navigator.share({ files: [file.current] }).catch((err) => {
      if (err?.name !== "AbortError") window.location.href = url; // share failed: open it instead
    });
  };

  return (
    <a className="tool-call done download" href={url} download={name} onClick={onClick}>
      <Icon />
      <span>{summary}</span>
      <DownloadIcon />
    </a>
  );
}

// One chip per tool call: a spinner while it runs, then a summary that expands to show details
function ToolCalls({ calls }) {
  return (
    <div className="tool-calls">
      {calls.map((c) => {
        const Icon = TOOL_ICONS[c.name] ?? ToolIcon;
        const state = c.status === "running" ? "running" : c.ok === false ? "failed" : "done";
        // A file the assistant made (create_pdf): the chip is its download button
        if (state === "done" && c.detail?.startsWith("/Assistant/api/files/")) {
          return <DownloadChip key={c.id} url={c.detail} summary={c.summary} Icon={Icon} />;
        }
        const head = (
          <>
            {state === "running" ? <span className="spinner" aria-hidden="true" /> : <Icon />}
            <span>{state === "running" ? `${c.label}…` : c.summary}</span>
          </>
        );
        return c.detail && state !== "running" ? (
          <details key={c.id} className={`tool-call ${state}`}>
            <summary>{head}</summary>
            <p>{c.detail}</p>
          </details>
        ) : (
          <div key={c.id} className={`tool-call ${state}`}>
            {head}
          </div>
        );
      })}
    </div>
  );
}

// Applies one streamed event to the assistant message being built
function applyEvent(msg, ev) {
  if (ev.type === "text") return { ...msg, text: msg.text + ev.text };
  // Text the model wrote before calling a tool; the real answer follows the tool result
  if (ev.type === "retract") return { ...msg, text: msg.text.slice(0, Math.max(0, msg.text.length - ev.chars)) };
  if (ev.type === "tool_start") {
    return { ...msg, tools: [...msg.tools, { id: ev.id, name: ev.name, label: ev.label, status: "running" }] };
  }
  if (ev.type === "job") return { ...msg, job: ev.job };
  if (ev.type === "tool_end") {
    return {
      ...msg,
      tools: msg.tools.map((t) => (t.id === ev.id ? { ...t, ...ev, status: "done" } : t)),
    };
  }
  return msg;
}

const titleOf = (c) => c.title ?? new Date(c.created_at).toLocaleString();

// Inline title editor: Enter or clicking away saves, Escape cancels
function RenameInput({ initial, onSave, onCancel }) {
  const [value, setValue] = useState(initial);
  const done = useRef(false);

  function finish(save) {
    if (done.current) return;
    done.current = true;
    if (save) onSave(value);
    else onCancel();
  }

  return (
    <input
      className="rename-input"
      value={value}
      onChange={(e) => setValue(e.target.value)}
      onKeyDown={(e) => {
        if (e.key === "Enter") finish(true);
        if (e.key === "Escape") finish(false);
      }}
      onBlur={() => finish(true)}
      onClick={(e) => e.stopPropagation()}
      placeholder="Chat name"
      maxLength={100}
      enterKeyHint="done"
      aria-label="Chat name"
      autoFocus
    />
  );
}

const MoonIcon = () => (
  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
    <path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z" />
  </svg>
);

export default function Chat({ user, onLogout, onUnauthorized }) {
  const [conversations, setConversations] = useState([]);
  const [activeId, setActiveId] = useState(null);
  const [messages, setMessages] = useState([]);
  const [input, setInput] = useState("");
  const inputRef = useRef(null);
  // Files attached to the next message: { key, filename, status: "uploading" | "ready" | "error", id, chars, parts, error }
  const [attachments, setAttachments] = useState([]);
  const fileRef = useRef(null);

  // The composer grows with its text (up to the CSS max-height, then it scrolls)
  useLayoutEffect(() => {
    const box = inputRef.current;
    if (!box) return;
    box.style.height = "auto";
    box.style.height = `${box.scrollHeight + box.offsetHeight - box.clientHeight}px`; // + borders
  }, [input]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  // What the main pane shows: the chat, the Memory list, or Settings
  const [view, setView] = useState("chat");
  const inChat = view === "chat";
  // Open by default on desktop, closed (drawer hidden) on phones
  const [sidebarOpen, setSidebarOpen] = useState(() => !mobile.matches);
  const [theme, toggleTheme] = useTheme();
  // Which title is being edited: { id, place: "sidebar" | "topbar" }
  const [renaming, setRenaming] = useState(null);
  const messagesRef = useRef(null);

  // Wraps fetch so an expired session sends the user back to the login screen
  async function api(url, options) {
    const res = await fetch(url, options);
    if (res.status === 401) {
      onUnauthorized();
      throw new Error("Session expired");
    }
    return res;
  }

  useEffect(() => {
    api("/Assistant/api/conversations")
      .then((res) => res.json())
      .then((list) => {
        setConversations(list);
        // A notification can link to a conversation (e.g. the morning brief): /Assistant/?c=<id>
        const linked = new URLSearchParams(window.location.search).get("c");
        if (linked) window.history.replaceState(null, "", window.location.pathname);
        // Otherwise pick up today's chat (the newest one started today, in local time) rather than
        // starting a new one. The list is newest first.
        const today = new Date().toDateString();
        const open = list.find((c) => c.id === linked) ?? list.find((c) => new Date(c.created_at).toDateString() === today);
        if (open) openConversation(open.id);
      })
      .catch((e) => setError(e.message));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Scrolls only the message list. scrollIntoView also scrolls every container around it (the
  // overflow-hidden .app too), which on iOS left the chat unscrollable after voice mode closed.
  useEffect(() => {
    const box = messagesRef.current;
    box?.scrollTo({ top: box.scrollHeight, behavior: "smooth" });
  }, [messages]);

  // Escape closes the drawer on phones
  useEffect(() => {
    if (!sidebarOpen) return;
    const onKey = (e) => e.key === "Escape" && mobile.matches && setSidebarOpen(false);
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [sidebarOpen]);

  // On phones the drawer covers the chat, so close it after picking something
  function closeOnMobile() {
    if (mobile.matches) setSidebarOpen(false);
  }

  function openView(name) {
    setView(name);
    closeOnMobile();
  }

  async function openConversation(id) {
    setView("chat");
    closeOnMobile();
    setActiveId(id);
    setError(null);
    await loadMessages(id);
  }

  async function loadMessages(id) {
    const res = await api(`/Assistant/api/conversations/${id}/exchanges`);
    const exchanges = await res.json();
    setMessages(
      exchanges.flatMap((ex) => [
        // user_text is empty for assistant-initiated messages such as the morning brief
        ...(ex.user_text || ex.attachments?.length
          ? [{ role: "user", text: ex.user_text, attachments: ex.attachments ?? [] }]
          : []),
        {
          role: "assistant",
          text: ex.assistant_text,
          tools: (ex.tool_calls ?? []).map((t, i) => ({ ...t, id: i, status: "done" })),
          job: ex.job ?? null,
        },
      ])
    );
  }

  // While a long-input job in this chat is queued or running, check its progress every few
  // seconds (only while the app is visible); once it ends, reload the chat to show the answer
  const activeJobs = messages.filter((m) => m.job && (m.job.status === "queued" || m.job.status === "running"))
    .map((m) => m.job.id).join(",");
  useEffect(() => {
    if (!activeJobs || !activeId) return;
    const conversation = activeId;
    const timer = setInterval(async () => {
      if (document.hidden) return;
      try {
        const jobs = await Promise.all(activeJobs.split(",").map((jobId) =>
          api(`/Assistant/api/jobs/${jobId}`).then((res) => (res.ok ? res.json() : null))));
        if (jobs.some((j) => j && j.status !== "queued" && j.status !== "running")) {
          await loadMessages(conversation);
          return;
        }
        setMessages((prev) => prev.map((m) => {
          const job = m.job && jobs.find((j) => j?.id === m.job.id);
          return job ? { ...m, job } : m;
        }));
      } catch {
        // a missed check is fine; the next one catches up
      }
    }, 3000);
    return () => clearInterval(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeJobs, activeId]);

  async function jobAction(job, action) {
    setError(null);
    const res = await api(`/Assistant/api/jobs/${job.id}/${action}`, { method: "POST" });
    if (!res.ok) setError((await errorDetail(res)) ?? `${action} failed: ${res.status}`);
    if (activeId) await loadMessages(activeId);
  }

  async function errorDetail(res) {
    try {
      const body = await res.json();
      return typeof body.detail === "string" ? body.detail : null;
    } catch {
      return null;
    }
  }

  async function attachFiles(files) {
    for (const file of files) {
      const key = `${file.name}-${Date.now()}-${Math.random()}`;
      setAttachments((prev) => [...prev, { key, filename: file.name, status: "uploading" }]);
      const update = (fields) => setAttachments((prev) => prev.map((a) => (a.key === key ? { ...a, ...fields } : a)));
      try {
        const form = new FormData();
        form.append("file", file);
        const res = await api("/Assistant/api/uploads", { method: "POST", body: form });
        if (!res.ok) {
          // A 413 without the app's own JSON message came from a proxy in front of it (nginx's
          // client_max_body_size, 1 MB by default), before the app saw the file
          const fallback = res.status === 413
            ? `${file.name} (${(file.size / 1048576).toFixed(1)} MB) is larger than the web server in front of the app accepts.`
            : `Upload failed: ${res.status}`;
          update({ status: "error", error: (await errorDetail(res)) ?? fallback });
          continue;
        }
        update({ status: "ready", ...(await res.json()) });
      } catch (err) {
        update({ status: "error", error: err.message });
      }
    }
  }

  async function newConversation() {
    const res = await api("/Assistant/api/conversations", { method: "POST" });
    const conv = await res.json();
    setConversations((prev) => [conv, ...prev]);
    setView("chat");
    closeOnMobile();
    setActiveId(conv.id);
    setMessages([]);
    return conv.id;
  }

  async function renameConversation(id, text) {
    setRenaming(null);
    const conv = conversations.find((c) => c.id === id);
    const title = text.trim() || null;
    if (!conv || conv.title === title) return;

    const setTitle = (t) =>
      setConversations((prev) => prev.map((c) => (c.id === id ? { ...c, title: t } : c)));
    setTitle(title);
    try {
      const res = await api(`/Assistant/api/conversations/${id}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ title: title ?? "" }),
      });
      if (!res.ok) throw new Error(`Rename failed: ${res.status}`);
    } catch (err) {
      setTitle(conv.title);
      setError(err.message);
    }
  }

  function renameInput(c, place) {
    return renaming?.id === c.id && renaming.place === place ? (
      <RenameInput
        initial={c.title ?? ""}
        onSave={(text) => renameConversation(c.id, text)}
        onCancel={() => setRenaming(null)}
      />
    ) : null;
  }

  async function deleteConversation(e, id) {
    e.stopPropagation();
    if (!window.confirm("Delete this chat? Its messages will also be removed from memory.")) return;
  
    const res = await api(`/Assistant/api/conversations/${id}`, { method: "DELETE" });
    if (!res.ok) {
      setError(`Delete failed: ${res.status}`);
      return;
    }
  
    setConversations((prev) => prev.filter((c) => c.id !== id));
    if (id === activeId) {
      setActiveId(null);
      setMessages([]);
    }
  }

  const ready = attachments.filter((a) => a.status === "ready");
  const uploading = attachments.some((a) => a.status === "uploading");
  const canSend = !busy && !uploading && (input.trim() || ready.length > 0);

  async function send(e) {
    e.preventDefault();
    const text = input.trim();
    if (!canSend) return;
    setInput("");
    setAttachments([]);
    await sendMessage(text, { attachments: ready });
  }

  // Sends a message and streams the reply into the chat. Voice mode uses it too: `voice` asks the
  // server for a reply suited to reading aloud, and `onEvent` sees every streamed event.
  // Resolves with { error } once the reply is complete.
  async function sendMessage(text, { voice = false, onEvent, attachments: files = [] } = {}) {
    if (busy) return { error: "Still working on the last message." };
    setBusy(true);
    setError(null);
    let failed = null;
    try {
      const id = activeId ?? (await newConversation());
      setMessages((prev) => [
        ...prev,
        { role: "user", text, attachments: files.map((a) => ({ filename: a.filename, chars: a.chars })) },
        { role: "assistant", text: "", tools: [], job: null },
      ]);

      const res = await api(`/Assistant/api/conversations/${id}/chat`, {
        method: "POST",
        // Asks for the event stream; without this header the server sends plain text
        headers: { "Content-Type": "application/json", Accept: "application/x-ndjson" },
        body: JSON.stringify({ message: text, voice, attachment_ids: files.map((a) => a.id) }),
      });
      if (!res.ok) throw new Error((await errorDetail(res)) ?? `Chat failed: ${res.status}`);

      // The reply streams as newline-delimited JSON events; a read can end mid-line, so keep the tail
      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const lines = buffer.split("\n");
        buffer = lines.pop();
        const events = lines.filter(Boolean).map((line) => JSON.parse(line));
        events.forEach((ev) => onEvent?.(ev));
        const failure = events.find((ev) => ev.type === "error");
        if (failure) {
          failed = failure.message;
          setError(failure.message);
        }
        const titled = events.find((ev) => ev.type === "title");
        if (titled) {
          setConversations((prev) => prev.map((c) => (c.id === id ? { ...c, title: titled.title } : c)));
        }
        setMessages((prev) => {
          const last = events.reduce(applyEvent, prev[prev.length - 1]);
          return [...prev.slice(0, -1), last];
        });
      }
    } catch (err) {
      failed = err.message;
      setError(err.message);
    } finally {
      setBusy(false);
    }
    return { error: failed };
  }

  // Voice mode keeps one function for its whole life; this ref always calls the latest sendMessage
  const sendRef = useRef(sendMessage);
  sendRef.current = sendMessage;
  const stableSend = useCallback((text, options) => sendRef.current(text, options), []);
  const [voiceOpen, setVoiceOpen] = useState(false);

  function openVoice() {
    unlockSpeech(); // iOS only allows speech and audio processing after a tap; this is that tap
    unlockMic();
    setView("chat");
    setVoiceOpen(true);
  }

  function closeVoice() {
    setVoiceOpen(false);
    // Undo any scrolling of the containers around the chat, and jump to the newest message
    document.scrollingElement?.scrollTo(0, 0);
    document.querySelector(".app")?.scrollTo(0, 0);
    requestAnimationFrame(() => {
      const box = messagesRef.current;
      box?.scrollTo({ top: box.scrollHeight });
    });
  }

  const activeConversation = conversations.find((c) => c.id === activeId);
  const heading =
    view === "memory" ? "Memory" : view === "settings" ? "Settings" : view === "usage" ? "AI usage"
      : activeConversation ? titleOf(activeConversation) : "New chat";

  return (
    <div className={`app ${sidebarOpen ? "sidebar-open" : ""}`}>
      <div className="backdrop" onClick={() => setSidebarOpen(false)} />

      <aside className="sidebar" aria-label="Chat history">
        <div className="sidebar-top">
          <button className="new-chat" onClick={newConversation} disabled={busy}>
            + New chat
          </button>
          <button
            className="icon-button"
            onClick={() => setSidebarOpen(false)}
            aria-label="Close sidebar"
            title="Close sidebar"
          >
            <MenuIcon />
          </button>
        </div>
        <ul>
          {conversations.map((c) => (
            <li
              key={c.id}
              className={c.id === activeId && inChat ? "active" : ""}
              onClick={() => !busy && !renaming && openConversation(c.id)}
            >
              {renameInput(c, "sidebar") ?? (
                <>
                  <span className="title">{titleOf(c)}</span>
                  <button
                    className="edit icon-button"
                    onClick={(e) => {
                      e.stopPropagation();
                      setRenaming({ id: c.id, place: "sidebar" });
                    }}
                    aria-label="Rename chat"
                    title="Rename"
                  >
                    <PencilIcon />
                  </button>
                </>
              )}
              <button
                className="delete icon-button"
                onClick={(e) => deleteConversation(e, c.id)}
                disabled={busy}
                aria-label="Delete chat"
              >
                ×
              </button>
            </li>
          ))}
        </ul>
        <button
          className={`memory-link ${view === "memory" ? "active" : ""}`}
          onClick={() => openView("memory")}
          disabled={busy}
        >
          Memory
        </button>
        <button
          className={`memory-link ${view === "settings" ? "active" : ""}`}
          onClick={() => openView("settings")}
          disabled={busy}
        >
          Settings
        </button>
        {user.owner && (
          <button
            className={`memory-link ${view === "usage" ? "active" : ""}`}
            onClick={() => openView("usage")}
            disabled={busy}
          >
            AI usage
          </button>
        )}
        <div className="account">
          <span className="username">{user.username}</span>
          <button
            className="icon-button"
            onClick={toggleTheme}
            aria-label={theme === "dark" ? "Switch to light mode" : "Switch to dark mode"}
            title={theme === "dark" ? "Light mode" : "Dark mode"}
          >
            {theme === "dark" ? <SunIcon /> : <MoonIcon />}
          </button>
          <button className="logout" onClick={onLogout} disabled={busy}>
            Log out
          </button>
        </div>
      </aside>

      <main className="chat">
        <header className="topbar">
          {!sidebarOpen && (
            <button
              className="icon-button"
              onClick={() => setSidebarOpen(true)}
              aria-label="Open chat history"
              title="Chat history"
            >
              <MenuIcon />
            </button>
          )}
          {(activeConversation && inChat && renameInput(activeConversation, "topbar")) || (
            <>
              <span className="heading">{heading}</span>
              {activeConversation && inChat && (
                <button
                  className="icon-button rename"
                  onClick={() => setRenaming({ id: activeConversation.id, place: "topbar" })}
                  aria-label="Rename chat"
                  title="Rename"
                >
                  <PencilIcon />
                </button>
              )}
            </>
          )}
          {inChat && (
            <button
              className="icon-button new-chat-button"
              onClick={newConversation}
              disabled={busy}
              aria-label="New chat"
              title="New chat"
            >
              <PlusIcon />
            </button>
          )}
        </header>

        {view === "memory" ? (
          <Memory api={api} />
        ) : view === "settings" ? (
          <Settings api={api} />
        ) : view === "usage" ? (
          <Usage api={api} />
        ) : (
          <>
            <div className="messages" ref={messagesRef}>
              {messages.length === 0 && <p className="empty">Start a conversation</p>}
              {messages.map((m, i) => (
                <div key={i} className={`bubble ${m.role}`}>
                  {m.role === "assistant" ? (
                    <>
                      {m.tools?.length > 0 && <ToolCalls calls={m.tools} />}
                      {m.text ? (
                        <ReactMarkdown
                          remarkPlugins={remarkPlugins}
                          rehypePlugins={rehypePlugins}
                          components={markdownComponents}
                        >
                          {mathDelimiters(m.text)}
                        </ReactMarkdown>
                      ) : busy && i === messages.length - 1 && !m.tools?.some((t) => t.status === "running") ? (
                        "..."
                      ) : null}
                      {m.job && (
                        <JobProgress job={m.job} onCancel={() => jobAction(m.job, "cancel")}
                          onRetry={() => jobAction(m.job, "retry")} />
                      )}
                    </>
                  ) : (
                    <>
                      {m.attachments?.length > 0 && (
                        <div className="attached">
                          {m.attachments.map((a, j) => (
                            <span key={j} className="file-chip"><FileIcon />{a.filename}</span>
                          ))}
                        </div>
                      )}
                      {m.text && <LongText text={m.text} />}
                    </>
                  )}
                </div>
              ))}
            </div>

            {error && <p className="error">{error}</p>}

            {attachments.length > 0 && (
              <div className="attachments">
                {attachments.map((a) => (
                  <span key={a.key} className={`file-chip ${a.status}`} title={a.error ?? ""}>
                    {a.status === "uploading" ? <span className="spinner" aria-hidden="true" /> : <FileIcon />}
                    <span className="name">{a.filename}</span>
                    <span className="meta">
                      {a.status === "uploading" ? "reading…" : a.status === "error" ? a.error
                        : a.parts > 1 ? `${formatChars(a.chars)}, read in ~${a.parts} parts` : formatChars(a.chars)}
                    </span>
                    <button type="button" className="remove" aria-label={`Remove ${a.filename}`}
                      onClick={() => setAttachments((prev) => prev.filter((x) => x.key !== a.key))}>×</button>
                  </span>
                ))}
              </div>
            )}

            <form className="composer" onSubmit={send}>
              <input ref={fileRef} type="file" accept={ATTACH_TYPES} multiple hidden
                onChange={(e) => {
                  attachFiles([...e.target.files]);
                  e.target.value = ""; // picking the same file again still fires onChange
                }} />
              <button type="button" className="icon-button attach-button" onClick={() => fileRef.current?.click()}
                disabled={busy} aria-label="Attach a file" title="Attach a file (PDF, spreadsheet, CSV, text)">
                <PaperclipIcon />
              </button>
              <textarea
                ref={inputRef}
                rows={1}
                value={input}
                onChange={(e) => setInput(e.target.value)}
                onKeyDown={(e) => {
                  // Enter sends; Shift+Enter adds a line (not while an IME is composing)
                  if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
                    e.preventDefault();
                    e.currentTarget.form.requestSubmit();
                  }
                }}
                placeholder="Message your assistant..."
                disabled={busy}
                autoFocus={!mobile.matches}
                enterKeyHint="send"
              />
              {voiceInputSupported && (
                <button type="button" className="icon-button mic-button" onClick={openVoice} disabled={busy}
                  aria-label="Talk to the assistant" title="Voice mode">
                  <MicIcon />
                </button>
              )}
              <button type="submit" disabled={!canSend}>
                Send
              </button>
            </form>
          </>
        )}
      </main>
      {voiceOpen && <VoiceMode sendMessage={stableSend} onClose={closeVoice} />}
    </div>
  );
}
