// SPDX-License-Identifier: GPL-3.0-only
package hu.keyboard.proof;

import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.Map;
import java.util.Set;

/**
 * Fork change 1: remembers, in memory only, which paste offers were already shown, expired or
 * pasted, so closing and reopening the keyboard neither restarts their lifetime nor offers the
 * same content again. Only opaque identities are kept, never the copied content itself.
 */
final class PasteOffer {
  private static final int MAX_REMEMBERED = 32;

  /** Identity to expiry time (wall clock) for offers seen and not yet pasted. */
  private final Map<String, Long> expiryById = new LinkedHashMap<>();
  /** Identities already pasted or expired; they must not be offered again. */
  private final Set<String> suppressed = new LinkedHashSet<>();

  /**
   * Whether this content may be offered now. The first sighting fixes the expiry from the event
   * time; later sightings of the same identity keep that expiry instead of restarting it.
   */
  boolean accept(String id, long eventAt, long lifetimeMs, long now) {
    if (id == null || suppressed.contains(id)) return false;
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
  }

  boolean suppressed(String id) {
    return id != null && suppressed.contains(id);
  }

  private void suppress(String id) {
    expiryById.remove(id);
    suppressed.add(id);
    while (suppressed.size() > MAX_REMEMBERED) suppressed.remove(suppressed.iterator().next());
  }

  private void trim() {
    while (expiryById.size() > MAX_REMEMBERED)
      expiryById.remove(expiryById.keySet().iterator().next());
  }
}
