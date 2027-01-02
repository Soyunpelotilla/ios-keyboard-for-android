// SPDX-License-Identifier: GPL-3.0-only
package hu.keyboard.proof;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.Locale;
import java.util.Map;
import java.util.Set;

/**
 * Fork change 1: remembers which paste offers were already shown, expired or pasted, so closing
 * and reopening the keyboard, Android killing its process or updating it over the installed copy
 * neither restarts their lifetime nor offers old content again. Each copy is offered in one
 * keyboard session only: shown once, it does not come back on the next opening, because Android
 * never tells the keyboard that the content was pasted somewhere else in the meantime. The
 * service persists only the encoded state below: SHA-256 identities, expiry times and session
 * numbers, never the copied content itself.
 */
final class PasteOffer {
  private static final int MAX_REMEMBERED = 32;

  /** Identity to expiry time (wall clock) for offers seen and not yet pasted. */
  private final Map<String, Long> expiryById = new LinkedHashMap<>();
  /** Identities already pasted or expired; they must not be offered again. */
  private final Set<String> suppressed = new LinkedHashSet<>();
  /** Identity to the session it was actually shown in; one session per copy. */
  private final Map<String, Long> shownSessionById = new LinkedHashMap<>();
  /** Current keyboard session; persisted so a restart never reuses an old number. */
  private long session;

  /** A new keyboard opening: offers shown in earlier sessions stay gone. */
  void beginSession() {
    session++;
  }

  /** The keyboard closed: whatever was shown this session is not offered again. */
  void closeSession() {
    java.util.List<String> shown = new java.util.ArrayList<>();
    for (Map.Entry<String, Long> entry : shownSessionById.entrySet())
      if (entry.getValue() == session) shown.add(entry.getKey());
    for (String id : shown) suppress(id);
    shownSessionById.clear();
  }

  /** The offer really reached the strip in this session; remember that. */
  void markShown(String id) {
    if (id == null || suppressed.contains(id)) return;
    shownSessionById.put(id, session);
    while (shownSessionById.size() > MAX_REMEMBERED)
      shownSessionById.remove(shownSessionById.keySet().iterator().next());
  }

  /**
   * Whether this content may be offered now. The first sighting fixes the expiry from the event
   * time; later sightings of the same identity keep that expiry instead of restarting it. Content
   * already shown in an earlier session is suppressed instead of offered again; content merely
   * seen but never shown (a field that accepts no image, a private field) may still be offered
   * the first time it can actually appear.
   */
  boolean accept(String id, long eventAt, long lifetimeMs, long now) {
    if (id == null || suppressed.contains(id)) return false;
    Long shownSession = shownSessionById.get(id);
    if (shownSession != null && shownSession != session) {
      suppress(id);
      return false;
    }
    Long expiry = expiryById.get(id);
    if (expiry == null) {
      expiry = eventAt + lifetimeMs;
      expiryById.put(id, expiry);
      trim();
    }
    if (now >= expiry) {
      suppress(id);
      return false;
    }
    return true;
  }

  /** The offer was pasted: never show this identity again. */
  void consume(String id) {
    if (id != null) suppress(id);
  }

  /** A genuine new copy of the same content: it may be offered again. */
  void forget(String id) {
    if (id == null) return;
    suppressed.remove(id);
    expiryById.remove(id);
    shownSessionById.remove(id);
  }

  boolean suppressed(String id) {
    return id != null && suppressed.contains(id);
  }

  /** Opaque identity for persistence: a SHA-256 hash, never the copied content. */
  static String identity(String kind, String value) {
    try {
      byte[] digest =
          MessageDigest.getInstance("SHA-256").digest(value.getBytes(StandardCharsets.UTF_8));
      StringBuilder out = new StringBuilder(kind).append(':');
      for (byte b : digest) out.append(String.format(Locale.ROOT, "%02x", b));
      return out.toString();
    } catch (Exception unavailable) {
      return kind + ":" + Integer.toHexString(value.hashCode()) + ":" + value.length();
    }
  }

  /**
   * Real copy time for a clipboard candidate. Android exposes it through
   * ClipDescription.getTimestamp() since API 26 (this app requires API 33), so a clip copied
   * hours ago stays old even when first seen after an update. A missing or implausible timestamp
   * is never treated as a fresh copy unless the clipboard listener actually observed the change;
   * otherwise only a previously persisted sighting time is reused, and an unknown pre-existing
   * clip gets 0, which is already expired.
   */
  static long clipEventAt(long clipTimestamp, long seenAt, boolean fromListener, long now) {
    if (clipTimestamp > 0 && clipTimestamp <= now + 60_000) return clipTimestamp;
    if (fromListener) return now;
    return seenAt > 0 ? seenAt : 0;
  }

  /** Whether a timestamp is a plausible Android clipboard copy time. */
  static boolean validClipTimestamp(long clipTimestamp, long now) {
    return clipTimestamp > 0 && clipTimestamp <= now + 60_000;
  }

  /**
   * Encodes only identities, expiry times and session numbers for private persistence across
   * process death and updates. No copied text, image URI or screenshot URI is included:
   * identities are hashes.
   */
  String encode() {
    StringBuilder out = new StringBuilder("v2\nN ").append(session);
    for (Map.Entry<String, Long> entry : expiryById.entrySet())
      out.append("\nE ").append(entry.getKey()).append(' ').append(entry.getValue());
    for (String id : suppressed) out.append("\nS ").append(id);
    for (Map.Entry<String, Long> entry : shownSessionById.entrySet())
      out.append("\nH ").append(entry.getKey()).append(' ').append(entry.getValue());
    return out.toString();
  }

  /** Restores encode() output (v1 or v2), ignoring malformed lines instead of failing. */
  void restore(String encoded) {
    expiryById.clear();
    suppressed.clear();
    shownSessionById.clear();
    session = 0;
    if (encoded == null) return;
    for (String line : encoded.split("\n")) {
      String[] parts = line.trim().split(" ");
      try {
        if (parts.length == 2 && "N".equals(parts[0])) {
          session = Math.max(session, Long.parseLong(parts[1]));
        } else if (parts.length == 3 && "E".equals(parts[0]) && validId(parts[1])) {
          expiryById.put(parts[1], Long.parseLong(parts[2]));
        } else if (parts.length == 2 && "S".equals(parts[0]) && validId(parts[1])) {
          suppressed.add(parts[1]);
        } else if (parts.length == 3 && "H".equals(parts[0]) && validId(parts[1])) {
          shownSessionById.put(parts[1], Long.parseLong(parts[2]));
          session = Math.max(session, shownSessionById.get(parts[1]));
        }
      } catch (NumberFormatException ignored) {
        // A corrupt line must not revive or break an offer.
      }
    }
    trim();
    while (suppressed.size() > MAX_REMEMBERED) suppressed.remove(suppressed.iterator().next());
    while (shownSessionById.size() > MAX_REMEMBERED)
      shownSessionById.remove(shownSessionById.keySet().iterator().next());
  }

  private static boolean validId(String id) {
    return id != null && id.matches("[A-Za-z0-9:_-]+");
  }

  /**
   * Title shown above the keyboard for copied text. A copied link on its own is shown as just
   * scheme and host (https://github.com/), because the full address never fits and ends in an
   * ellipsis; tapping still pastes the complete original text, which this never modifies.
   * Anything else keeps the plain preview: whitespace collapsed, first 40 characters.
   */
  static String displayTitle(String text) {
    if (text == null) return null;
    String trimmed = text.strip();
    String url = urlTitle(trimmed);
    if (url != null) return url;
    String preview = trimmed.replaceAll("\\s+", " ");
    return preview.length() > 40 ? preview.substring(0, 40) : preview;
  }

  /** Scheme + host + "/" for a lone http/https (or www.) link, else null. */
  private static String urlTitle(String text) {
    if (text.isEmpty()) return null;
    for (int i = 0; i < text.length(); i++)
      if (Character.isWhitespace(text.charAt(i))) return null; // a sentence, not a lone link
    String lower = text.toLowerCase(Locale.ROOT);
    String scheme = null;
    String rest = text;
    if (lower.startsWith("https://")) {
      scheme = "https";
      rest = text.substring(8);
    } else if (lower.startsWith("http://")) {
      scheme = "http";
      rest = text.substring(7);
    } else if (!lower.startsWith("www.")) {
      return null;
    }
    int end = rest.length();
    for (int i = 0; i < rest.length(); i++) {
      char c = rest.charAt(i);
      if (c == '/' || c == '?' || c == '#') {
        end = i;
        break;
      }
    }
    String authority = rest.substring(0, end);
    int at = authority.lastIndexOf('@');
    if (at >= 0) authority = authority.substring(at + 1); // never show credentials
    String host = authority;
    String port = "";
    if (authority.startsWith("[")) {
      int close = authority.indexOf(']');
      if (close < 0) return null;
      host = authority.substring(0, close + 1);
      String tail = authority.substring(close + 1);
      if (!tail.isEmpty()) {
        if (!tail.startsWith(":") || !digits(tail.substring(1))) return null;
        port = tail;
      }
      if (!host.substring(1, host.length() - 1).contains(":")) return null;
    } else {
      int colon = authority.lastIndexOf(':');
      if (colon >= 0) {
        if (!digits(authority.substring(colon + 1))) return null;
        host = authority.substring(0, colon);
        port = authority.substring(colon);
      }
      if (!validHost(host)) return null;
    }
    host = host.toLowerCase(Locale.ROOT);
    return (scheme == null ? "" : scheme + "://") + host + port + "/";
  }

  private static boolean digits(String value) {
    if (value.isEmpty()) return false;
    for (int i = 0; i < value.length(); i++)
      if (!Character.isDigit(value.charAt(i))) return false;
    return true;
  }

  private static boolean validHost(String host) {
    if (host.isEmpty() || host.startsWith(".") || host.endsWith(".") || host.contains(".."))
      return false;
    boolean dot = false;
    for (int i = 0; i < host.length(); i++) {
      char c = host.charAt(i);
      if (c == '.') dot = true;
      else if (!Character.isLetterOrDigit(c) && c != '-') return false;
    }
    // A lone word after a scheme is a host only if it is localhost; otherwise
    // require a dot so ordinary text like "http://hola" stays a plain preview.
    return dot || host.equalsIgnoreCase("localhost");
  }

  private void suppress(String id) {
    expiryById.remove(id);
    shownSessionById.remove(id);
    suppressed.add(id);
    while (suppressed.size() > MAX_REMEMBERED) suppressed.remove(suppressed.iterator().next());
  }

  private void trim() {
    while (expiryById.size() > MAX_REMEMBERED)
      expiryById.remove(expiryById.keySet().iterator().next());
  }
}
