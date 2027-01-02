#!/usr/bin/env python3
"""Fork changes 1 (paste offers), 2 (delete slider), 3 (next-word prediction),
4 (on-device learning for those predictions), 5 (iOS-style emoji suggestions),
6 (automatic dictation punctuation), 7 (hide after search), 8 (better
predictions: two-word context, recency, taps and personal words), 9 (a
magnifying glass instead of the Search label), 10 (a right arrow instead
of the Go label, plus a dot key beside the space bar in web fields) on a
fresh upstream checkout.

Every edit is anchored on exact upstream text. If upstream changed those lines,
this script fails and the workflow publishes nothing. Running it twice changes
nothing the second time.
"""
import re
import sys
from pathlib import Path

ROOT = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
HERE = Path(__file__).resolve().parent
MAIN = ROOT / "ui-demo/app/src/main"
JAVA = MAIN / "java/hu/keyboard/proof"

changed = []


def edit(path, old, new, count=1, marker=None):
    text = path.read_text(encoding="utf-8")
    if new in text or (marker is not None and marker in text):
        return  # already applied (several replacements contain their anchor)
    found = text.count(old)
    if found < count:
        raise SystemExit(f"PATCH ANCHOR MISSING in {path.relative_to(ROOT)}: {old[:90]!r}")
    path.write_text(text.replace(old, new, count), encoding="utf-8")
    changed.append(str(path.relative_to(ROOT)))


def edit_any(path, variants, marker=None):
    """Like edit(), for anchors that differ between the author's latest
    release tag (what the workflow builds) and their main branch: the strip
    latch landed on main after v0.8.4-preview was tagged, so change 3 must
    fit both shapes. First variant whose anchor is present wins; if any
    variant's replacement is already there, nothing changes."""
    text = path.read_text(encoding="utf-8")
    if marker is not None and marker in text:
        return  # already applied, then rewritten by a later change
    if any(new in text for _, new in variants):
        return  # already applied, in either shape
    for old, new in variants:
        if old in text:
            path.write_text(text.replace(old, new, 1), encoding="utf-8")
            changed.append(str(path.relative_to(ROOT)))
            return
    raise SystemExit(
        f"PATCH ANCHOR MISSING in {path.relative_to(ROOT)}: {variants[0][0][:90]!r}"
    )


def copy_new(source, target):
    content = source.read_text(encoding="utf-8")
    if target.exists():
        if target.read_text(encoding="utf-8") == content:
            return
        raise SystemExit(f"PATCH FILE CONFLICT: {target.relative_to(ROOT)} already differs")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    changed.append(str(target.relative_to(ROOT)))


# ---------------------------------------------------------------- new files
copy_new(HERE / "files/PasteOffer.java", JAVA / "PasteOffer.java")
copy_new(
    HERE / "files/PasteOfferTest.java",
    ROOT / "ui-demo/app/src/test/java/hu/keyboard/proof/PasteOfferTest.java",
)

# ---------------------------------------------------------------- manifest
manifest = MAIN / "AndroidManifest.xml"
edit(
    manifest,
    '    <uses-permission android:name="android.permission.RECORD_AUDIO"/>\n',
    '    <uses-permission android:name="android.permission.RECORD_AUDIO"/>\n'
    '    <!-- Fork change 1: only requested when recent-screenshot offers are enabled. -->\n'
    '    <uses-permission android:name="android.permission.READ_MEDIA_IMAGES"/>\n'
    '    <uses-permission android:name="android.permission.READ_MEDIA_VISUAL_USER_SELECTED"/>\n',
)
edit(
    manifest,
    '    <queries><intent><action android:name="android.speech.RecognitionService"/></intent></queries>\n',
    '    <queries><intent><action android:name="android.speech.RecognitionService"/></intent>'
    '<intent><action android:name="android.intent.action.MAIN"/>'
    '<category android:name="android.intent.category.LAUNCHER"/></intent></queries>\n',
)

# ---------------------------------------------------------------- service
service = JAVA / "KeyboardService.java"

edit(
    service,
    '                if (k == null || "clipboard_suggest".equals(k)) clipChanged();',
    '                if (k == null || "clipboard_suggest".equals(k)\n'
    '                    || "paste_screenshots".equals(k)) refreshStrip();',
)
edit(
    service,
    "  private final ClipboardOffer clipboardOffer = new ClipboardOffer();",
    """  // Fork change 1: paste offers for copied text, copied images and recent screenshots.
  private static final long CLIP_LIFETIME_MS = 90_000, SHOT_LIFETIME_MS = 90_000;
  private final PasteOffer pasteOffer = new PasteOffer();
  private android.content.SharedPreferences pastePrefs;
  private boolean pasteStateLoaded;
  private String pasteStateSaved;
  private String clipSeenId, clipSource;
  private long clipSeenAt;
  private int pasteKind; // 0 none, 1 text, 2 copied image, 3 screenshot
  private String pasteId, pasteText, pasteUri, pasteMime;
  private android.graphics.Bitmap pasteThumb;
  private String pasteThumbId;
  private ClipCandidate shotCache;
  private long shotCacheAt;""",
)
# Closing/reopening must not re-read the clipboard as a fresh copy.
edit(service, "    clipboardOffer.clear();", "    clearPasteCurrent();", count=3)
edit(
    service,
    """    if (root != null) showLetters(true);
    clipChanged();""",
    """    if (root != null) showLetters(true);
    loadPasteState();
    refreshStrip();""",
)
old_clip_block = '''  private String readClipboardText() {
    if (clipboard == null) return null;
    try {
      ClipData clip = clipboard.getPrimaryClip();
      if (clip == null || clip.getItemCount() == 0) return null;
      ClipDescription description = clip.getDescription();
      if (description.getExtras() != null
          && description.getExtras().getBoolean(ClipDescription.EXTRA_IS_SENSITIVE)) return null;
      CharSequence value = clip.getItemAt(0).getText();
      return value == null ? null : value.toString();
    } catch (SecurityException denied) {
      return null;
    }
  }

  private void clipChanged() {
    clipboardOffer.refresh(clipboardAllowed(), SystemClock.elapsedRealtime(), this::readClipboardText);
    refreshStrip();
  }
'''

new_clip_block = '''  /** One paste candidate: copied text, a copied image, or the latest recent screenshot. */
  private static final class ClipCandidate {
    String id, text, uri, mime, source;
    long eventAt;
  }

  private void clearPasteCurrent() {
    pasteKind = 0;
    pasteId = pasteText = pasteUri = pasteMime = null;
    if (keyboard != null) keyboard.setPasteDisplay(null, null, null);
  }

  private boolean photosGranted() {
    return checkSelfPermission(Manifest.permission.READ_MEDIA_IMAGES)
            == PackageManager.PERMISSION_GRANTED
        || (android.os.Build.VERSION.SDK_INT >= 34
            && checkSelfPermission(Manifest.permission.READ_MEDIA_VISUAL_USER_SELECTED)
                == PackageManager.PERMISSION_GRANTED);
  }

  private boolean screenshotsAllowed() {
    return inputViewActive && !searching && !privateEditor(getCurrentInputEditorInfo())
        && settings.enabled("paste_screenshots", false) && photosGranted();
  }

  private static String identity(String kind, String value) {
    return PasteOffer.identity(kind, value);
  }

  /**
   * Loads the private paste-offer memory once: hashed identities and times only, never copied
   * text or image URIs. It survives updating over the installed keyboard and process death, so
   * an old clip is not treated as freshly copied after either.
   */
  private void loadPasteState() {
    if (pasteStateLoaded) return;
    pasteStateLoaded = true;
    pastePrefs = getSharedPreferences("paste_offer_v1", MODE_PRIVATE);
    pasteOffer.restore(pastePrefs.getString("state", null));
    clipSeenId = pastePrefs.getString("clip_id", null);
    clipSeenAt = pastePrefs.getLong("clip_at", 0);
    pasteStateSaved = pasteOffer.encode() + "|" + clipSeenId + "|" + clipSeenAt;
  }

  /** Persists hashed identities/times only, and only when they actually changed. */
  private void savePasteState() {
    loadPasteState();
    String state = pasteOffer.encode();
    String saved = state + "|" + clipSeenId + "|" + clipSeenAt;
    if (saved.equals(pasteStateSaved)) return;
    pasteStateSaved = saved;
    pastePrefs
        .edit()
        .putString("state", state)
        .putString("clip_id", clipSeenId)
        .putLong("clip_at", clipSeenAt)
        .commit();
  }

  /** Label of the app being typed in, when a copy happens with the keyboard open there. */
  private String editorLabel() {
    EditorInfo info = getCurrentInputEditorInfo();
    String pkg = info == null ? null : info.packageName;
    if (pkg == null || pkg.equals(getPackageName()) || pkg.equals("android")
        || pkg.equals("com.android.systemui")) return null;
    try {
      CharSequence label =
          getPackageManager().getApplicationLabel(getPackageManager().getApplicationInfo(pkg, 0));
      return label == null || label.toString().isBlank() ? null : label.toString();
    } catch (Exception unknown) {
      return null;
    }
  }

  /**
   * Reads the clipboard only when offers are enabled. Android's real copy timestamp
   * (ClipDescription.getTimestamp(), API 26+, and this app requires API 33) decides freshness,
   * so a clip copied hours ago is already expired when first seen after an update or process
   * death. A genuine observed change fixes the time and, if the keyboard is open in the app
   * copied from, its label; merely reopening or enabling the setting never revives old, pasted
   * or expired content. If a device reports no timestamp, only an observed change or a persisted
   * sighting counts as fresh; an unknown pre-existing clip is treated as expired.
   */
  private ClipCandidate readClipCandidate(boolean fromListener) {
    if (clipboard == null || !settings.enabled("clipboard_suggest", false)) return null;
    try {
      ClipData clip = clipboard.getPrimaryClip();
      if (clip == null || clip.getItemCount() == 0) return null;
      ClipDescription description = clip.getDescription();
      if (description.getExtras() != null
          && description.getExtras().getBoolean(ClipDescription.EXTRA_IS_SENSITIVE)) return null;
      ClipCandidate candidate = new ClipCandidate();
      CharSequence value = clip.getItemAt(0).getText();
      if (value != null && !value.toString().isBlank()) {
        candidate.text = value.toString();
        candidate.id = identity("clip", candidate.text);
      } else {
        android.net.Uri uri = clip.getItemAt(0).getUri();
        String[] images = description.filterMimeTypes("image/*");
        if (uri == null || images.length == 0) return null;
        candidate.uri = uri.toString();
        candidate.mime = images[0];
        candidate.id = identity("image", candidate.uri + "|" + candidate.mime);
      }
      loadPasteState();
      long now = System.currentTimeMillis();
      long clipTimestamp = description.getTimestamp();
      boolean sameClip = candidate.id.equals(clipSeenId);
      boolean recopied =
          PasteOffer.validClipTimestamp(clipTimestamp, now) && clipTimestamp > clipSeenAt;
      if (fromListener || !sameClip || recopied) {
        clipSeenId = candidate.id;
        clipSeenAt =
            PasteOffer.clipEventAt(
                clipTimestamp, sameClip && !recopied ? clipSeenAt : 0, fromListener, now);
        clipSource = fromListener && inputViewActive ? editorLabel() : null;
        // A real new copy (observed, or proved by a newer/recent Android timestamp after the
        // process was dead) may offer the same content again. An unknown-age pre-existing clip
        // keeps any suppression and gets eventAt 0, so accept() expires it instead of reviving it.
        if (fromListener || clipSeenAt > 0) pasteOffer.forget(candidate.id);
        savePasteState();
      }
      candidate.eventAt = clipSeenAt;
      candidate.source = clipSource;
      return candidate;
    } catch (SecurityException denied) {
      return null;
    }
  }

  /** Only the latest screenshot of the last 90 seconds, queried at most every five seconds. */
  private ClipCandidate screenshotCandidate() {
    if (!screenshotsAllowed()) return null;
    long now = System.currentTimeMillis();
    if (now - shotCacheAt < 5_000) return shotCache;
    shotCacheAt = now;
    shotCache = null;
    String[] projection = {
      android.provider.MediaStore.Images.Media._ID,
      android.provider.MediaStore.Images.Media.DATE_TAKEN,
      android.provider.MediaStore.Images.Media.DATE_ADDED,
      android.provider.MediaStore.Images.Media.MIME_TYPE
    };
    try (android.database.Cursor cursor =
        getContentResolver()
            .query(
                android.provider.MediaStore.Images.Media.EXTERNAL_CONTENT_URI,
                projection,
                android.provider.MediaStore.Images.Media.RELATIVE_PATH + " LIKE ? OR "
                    + android.provider.MediaStore.Images.Media.BUCKET_DISPLAY_NAME + " = ?",
                new String[] {"%Screenshots%", "Screenshots"},
                android.provider.MediaStore.Images.Media.DATE_TAKEN + " DESC")) {
      if (cursor == null || !cursor.moveToFirst()) return null;
      long taken = cursor.getLong(1);
      if (taken <= 0) taken = cursor.getLong(2) * 1000;
      if (taken <= 0 || now - taken > SHOT_LIFETIME_MS || taken - now > 60_000) return null;
      ClipCandidate candidate = new ClipCandidate();
      candidate.uri =
          android.content.ContentUris.withAppendedId(
                  android.provider.MediaStore.Images.Media.EXTERNAL_CONTENT_URI, cursor.getLong(0))
              .toString();
      candidate.mime = cursor.getString(3);
      if (candidate.mime == null) candidate.mime = "image/*";
      candidate.eventAt = taken;
      candidate.id = identity("shot", candidate.uri + "|" + taken);
      shotCache = candidate;
      return candidate;
    } catch (Exception denied) {
      return null;
    }
  }

  private boolean editorAcceptsImage(String mime) {
    EditorInfo info = getCurrentInputEditorInfo();
    if (info == null || info.contentMimeTypes == null || mime == null) return false;
    for (String pattern : info.contentMimeTypes)
      if (ClipDescription.compareMimeTypes(mime, pattern)) return true;
    return false;
  }

  private android.graphics.Bitmap thumbnail(String id, String uri) {
    if (id.equals(pasteThumbId)) return pasteThumb;
    pasteThumbId = id;
    pasteThumb = null;
    try {
      pasteThumb =
          getContentResolver()
              .loadThumbnail(android.net.Uri.parse(uri), new android.util.Size(256, 256), null);
    } catch (Exception unavailable) {
      pasteThumb = null;
    }
    return pasteThumb;
  }

  /** Chooses the most recent offerable item and paints it; returns its title or null. */
  private String updatePasteDisplay() {
    if (keyboard == null) return null;
    if (!inputViewActive || searching || privateEditor(getCurrentInputEditorInfo())
        || !stripEnabled()) {
      clearPasteCurrent();
      return null;
    }
    long now = System.currentTimeMillis();
    ClipCandidate clip = clipboardAllowed() ? readClipCandidate(false) : null;
    ClipCandidate shot = screenshotCandidate();
    boolean clipOk =
        clip != null
            && pasteOffer.accept(clip.id, clip.eventAt, CLIP_LIFETIME_MS, now)
            && (clip.text != null || editorAcceptsImage(clip.mime));
    boolean shotOk =
        shot != null
            && pasteOffer.accept(shot.id, shot.eventAt, SHOT_LIFETIME_MS, now)
            && editorAcceptsImage(shot.mime);
    ClipCandidate chosen =
        clipOk && shotOk ? (shot.eventAt > clip.eventAt ? shot : clip)
            : clipOk ? clip : shotOk ? shot : null;
    if (chosen == null) {
      savePasteState();
      clearPasteCurrent();
      return null;
    }
    // One slot, as on iOS: the newest item discards the older one, so nothing
    // older waits behind it to appear after pasting.
    ClipCandidate other = chosen == clip ? shot : clip;
    if (other != null && !other.id.equals(chosen.id)) pasteOffer.consume(other.id);
    pasteId = chosen.id;
    pasteText = chosen.text;
    pasteUri = chosen.uri;
    pasteMime = chosen.mime;
    String title, subtitle;
    android.graphics.Bitmap thumb = null;
    if (chosen.text != null) {
      pasteKind = 1;
      // A lone copied link shows only scheme + host (https://github.com/);
      // pasteText keeps the full original, so tapping pastes it complete.
      title = PasteOffer.displayTitle(chosen.text);
      subtitle = chosen.source == null ? null : getString(R.string.paste_from, chosen.source);
    } else {
      pasteKind = chosen == shot ? 3 : 2;
      title = getString(R.string.paste_photo);
      subtitle = getString(chosen == shot ? R.string.paste_screenshot : R.string.paste_image);
      thumb = thumbnail(chosen.id, chosen.uri);
    }
    keyboard.setPasteDisplay(title, subtitle, thumb);
    savePasteState();
    return title;
  }

  private void clipChanged() {
    // A real copy: fix its time and source now, even if the keyboard is closed.
    readClipCandidate(true);
    refreshStrip();
  }
'''
edit(service, old_clip_block, new_clip_block)

edit(
    service,
    "    String preview = clipboardOffer.preview(clipboardAllowed(), SystemClock.elapsedRealtime());",
    "    String preview = updatePasteDisplay();",
)

old_pick = """    InputConnection ic = getCurrentInputConnection();
    String clip = clipboardOffer.take(clipboardAllowed(), SystemClock.elapsedRealtime());
    if (clip == null || ic == null) return;
    composition.finish();
    ic.commitText(clip, 1);
    refreshStrip();"""
new_pick = """    InputConnection ic = getCurrentInputConnection();
    if (pasteKind == 0 || ic == null) return;
    composition.finish();
    boolean done;
    if (pasteKind == 1) {
      ic.commitText(pasteText, 1);
      done = true;
    } else {
      InputContentInfo content =
          new InputContentInfo(
              android.net.Uri.parse(pasteUri),
              new ClipDescription("image", new String[] {pasteMime}),
              null);
      done =
          ic.commitContent(
              content, InputConnection.INPUT_CONTENT_GRANT_READ_URI_PERMISSION, null);
    }
    if (done) {
      pasteOffer.consume(pasteId);
      savePasteState();
      clearPasteCurrent();
    }
    refreshStrip();"""
edit(service, old_pick, new_pick)

# ---------------------------------------------------------------- view
view = JAVA / "KeyboardProofView.java"
edit(
    view,
    "  private String clipPreview, dictation;",
    """  private String clipPreview, dictation;
  // Fork change 1: two-line paste offer with an optional real thumbnail.
  private String pasteTitle, pasteSubtitle;
  private Bitmap pasteThumb;

  public void setPasteDisplay(String title, String subtitle, Bitmap thumb) {
    pasteTitle = title;
    pasteSubtitle = subtitle;
    pasteThumb = thumb;
    invalidate();
  }""",
)
edit(
    view,
    "      return new String[] {null, clipPreview == null ? null : getContext().getString(R.string.paste_preview, clipPreview), null};",
    "      return new String[] {null, clipPreview, null};",
)
edit(
    view,
    """      fill(Color.BLACK);
      paint.setTypeface(font);
      float size = 46;""",
    """      if (idleClip && pasteTitle != null) {
        drawPaste(c, dark, cell);
        continue;
      }
      // Advised words gray like current iOS, same size; the highlighted
      // correction, dictation and a suggested emoji keep the ink colour.
      boolean advisedWord =
          !idleClip
              && !highlight
              && (emojiSuggestion == null || !emojiSuggestion.equals(slots[i]));
      fill(
          advisedWord
              ? (dark ? EnterKey.SUGGESTION_GRAY_DARK : EnterKey.SUGGESTION_GRAY_LIGHT)
              : Color.BLACK);
      paint.setTypeface(font);
      float size = 46;""",
)
edit(
    view,
    "  private int stripSlotAt(float x, float y) {",
    """  /** Copied text centred, or a thumbnail with Foto / Pegar imagen|captura beside it. */
  private void drawPaste(Canvas c, boolean dark, RectF cell) {
    paint.setTypeface(font);
    paint.setTextSize(44);
    String title = ellipsize(pasteTitle, cell.width() - (pasteThumb == null ? 72 : 240));
    float titleWidth = paint.measureText(title);
    String subtitle = pasteSubtitle;
    float subtitleWidth = 0;
    if (subtitle != null) {
      paint.setTextSize(30);
      subtitle = ellipsize(subtitle, cell.width() - (pasteThumb == null ? 72 : 240));
      subtitleWidth = paint.measureText(subtitle);
    }
    float textX;
    Paint.Align align;
    if (pasteThumb != null) {
      float thumbSize = cell.height() - 20;
      float textWidth = Math.max(titleWidth, subtitleWidth);
      float startX = cell.centerX() - (thumbSize + 24 + textWidth) / 2;
      RectF dst = new RectF(startX, cell.top + 10, startX + thumbSize, cell.bottom - 10);
      c.save();
      Path clip = new Path();
      clip.addRoundRect(dst, 18, 18, Path.Direction.CW);
      c.clipPath(clip);
      fill(Color.WHITE);
      paint.setFilterBitmap(true);
      c.drawBitmap(pasteThumb, null, dst, paint);
      c.restore();
      textX = startX + thumbSize + 24;
      align = Paint.Align.LEFT;
    } else {
      textX = cell.centerX();
      align = Paint.Align.CENTER;
    }
    // fill() resets the paint, so the alignment goes after it, not before.
    fill(Color.BLACK);
    paint.setTypeface(font);
    paint.setTextSize(44);
    paint.setTextAlign(align);
    c.drawText(title, textX, cell.centerY() + (subtitle == null ? 15 : -6), paint);
    if (subtitle != null) {
      fill(Color.rgb(108, 108, 118));
      paint.setTypeface(font);
      paint.setTextSize(30);
      paint.setTextAlign(align);
      c.drawText(subtitle, textX, cell.centerY() + 36, paint);
    }
  }

  private String ellipsize(String value, float room) {
    if (paint.measureText(value) <= room) return value;
    while (value.length() > 1 && paint.measureText(value + "…") > room)
      value = value.substring(0, value.length() - 1);
    return value + "…";
  }

  private int stripSlotAt(float x, float y) {""",
    marker="private void drawPaste(Canvas c, boolean dark, RectF cell)",
)

# ---------------------------------------------------------------- settings
settings = JAVA / "SettingsActivity.java"
edit(
    settings,
    """    toggle(getString(R.string.offer_clipboard), "clipboard_suggest", false);
    note(
        getString(R.string.suggestions_note));""",
    """    toggle(getString(R.string.offer_clipboard), "clipboard_suggest", false);
    toggle(getString(R.string.offer_screenshots), "paste_screenshots", false,
        () -> requestPermissions(photosPermissions(), 32));
    note(
        getString(R.string.suggestions_note));
    note(
        getString(R.string.screenshots_note));""",
)
edit(
    settings,
    "  private void correction() {",
    """  private String[] photosPermissions() {
    return android.os.Build.VERSION.SDK_INT >= 34
        ? new String[] {
            android.Manifest.permission.READ_MEDIA_IMAGES,
            android.Manifest.permission.READ_MEDIA_VISUAL_USER_SELECTED
          }
        : new String[] {android.Manifest.permission.READ_MEDIA_IMAGES};
  }

  private void correction() {""",
)
edit(
    settings,
    "  private void toggle(String title, String key, boolean fallback) {",
    """  private void toggle(String title, String key, boolean fallback) {
    toggle(title, key, fallback, null);
  }

  private void toggle(String title, String key, boolean fallback, Runnable onEnable) {""",
)
edit(
    settings,
    "        (button, value) -> settings.prefs.edit().putBoolean(key, value).apply());",
    """        (button, value) -> {
          settings.prefs.edit().putBoolean(key, value).apply();
          if (value && onEnable != null) onEnable.run();
        });""",
)

# ---------------------------------------------------------------- strings (all 9 locales)
LOCALES = {
    "values": {
        "offer_clipboard": "Offer copied text and images",
        "suggestions_note": "Tap a suggestion to insert it with a space. If clipboard offers are enabled, recently copied text or an image can be pasted from the strip. No clipboard history or copied content is stored; only a hash and time are remembered so old or already pasted content is not offered again.",
        "paste_from": "Paste from %1$s",
        "paste_photo": "Photo",
        "paste_image": "Paste image",
        "paste_screenshot": "Paste screenshot",
        "offer_screenshots": "Offer recent screenshots",
        "screenshots_note": "Off by default. Turning it on asks for photo permission so the keyboard can offer only your latest screenshot from the last 90 seconds, with no history. It appears only in apps that accept pasted images.",
    },
    "values-es": {
        "offer_clipboard": "Ofrecer texto e imágenes copiados",
        "suggestions_note": "Toca una sugerencia para insertarla con un espacio. Si se activa, el texto o la imagen que acabas de copiar se puede pegar desde la franja. No se guarda historial ni lo copiado; solo una huella y la hora para que lo viejo o ya pegado no vuelva a salir.",
        "paste_from": "Pegar desde %1$s",
        "paste_photo": "Foto",
        "paste_image": "Pegar imagen",
        "paste_screenshot": "Pegar captura",
        "offer_screenshots": "Ofrecer capturas recientes",
        "screenshots_note": "Apagado por defecto. Al activarlo pide permiso de fotos para ofrecer solo tu última captura de los últimos 90 segundos, sin historial. Solo sale en apps que aceptan pegar imágenes.",
    },
    "values-hu": {
        "offer_clipboard": "Másolt szöveg és kép felajánlása",
        "suggestions_note": "Koppints egy javaslatra a szóközzel való beillesztéshez. Bekapcsolva a frissen másolt szöveg vagy kép a sávból beilleszthető. Nincs előzmény vagy másolt tartalom tárolva; csak egy lenyomat és időpont marad meg, hogy a régi vagy már beillesztett tartalom ne jelenjen meg újra.",
        "paste_from": "Beillesztés innen: %1$s",
        "paste_photo": "Fotó",
        "paste_image": "Kép beillesztése",
        "paste_screenshot": "Képernyőkép beillesztése",
        "offer_screenshots": "Friss képernyőképek felajánlása",
        "screenshots_note": "Alapból kikapcsolva. Bekapcsoláskor fotóengedélyt kér, hogy csak az utolsó 90 másodperc legfrissebb képernyőképét ajánlja fel, előzmény nélkül. Csak képet fogadó alkalmazásokban jelenik meg.",
    },
    "values-de": {
        "offer_clipboard": "Kopierten Text und Bilder anbieten",
        "suggestions_note": "Tippe auf einen Vorschlag, um ihn mit Leerzeichen einzufügen. Bei aktivierter Zwischenablage kann frisch kopierter Text oder ein Bild aus der Leiste eingefügt werden. Es werden kein Verlauf und keine kopierten Inhalte gespeichert; nur ein Hash und die Zeit bleiben, damit Altes oder Eingefügtes nicht erneut angeboten wird.",
        "paste_from": "Einfügen aus %1$s",
        "paste_photo": "Foto",
        "paste_image": "Bild einfügen",
        "paste_screenshot": "Screenshot einfügen",
        "offer_screenshots": "Aktuelle Screenshots anbieten",
        "screenshots_note": "Standardmäßig aus. Beim Einschalten wird die Fotoerlaubnis erfragt, um nur den neuesten Screenshot der letzten 90 Sekunden anzubieten, ohne Verlauf. Nur in Apps, die eingefügte Bilder annehmen.",
    },
    "values-fr": {
        "offer_clipboard": "Proposer le texte et les images copiés",
        "suggestions_note": "Touchez une suggestion pour l’insérer avec une espace. Si activé, le texte ou l’image copiés à l’instant peuvent être collés depuis la barre. Aucun historique ni contenu copié n’est conservé ; seuls une empreinte et l’heure sont retenus pour que l’ancien ou le déjà collé ne réapparaisse pas.",
        "paste_from": "Coller depuis %1$s",
        "paste_photo": "Photo",
        "paste_image": "Coller l’image",
        "paste_screenshot": "Coller la capture",
        "offer_screenshots": "Proposer les captures récentes",
        "screenshots_note": "Désactivé par défaut. L’activation demande l’accès aux photos pour proposer uniquement votre dernière capture des 90 dernières secondes, sans historique. Uniquement dans les apps qui acceptent les images collées.",
    },
    "values-it": {
        "offer_clipboard": "Proponi testo e immagini copiati",
        "suggestions_note": "Tocca un suggerimento per inserirlo con uno spazio. Se attivato, il testo o l’immagine appena copiati possono essere incollati dalla barra. Non vengono salvati cronologia né contenuti copiati; restano solo un’impronta e l’ora, così ciò che è vecchio o già incollato non viene riproposto.",
        "paste_from": "Incolla da %1$s",
        "paste_photo": "Foto",
        "paste_image": "Incolla immagine",
        "paste_screenshot": "Incolla screenshot",
        "offer_screenshots": "Proponi screenshot recenti",
        "screenshots_note": "Disattivato per impostazione predefinita. Attivandolo chiede il permesso foto per proporre solo l’ultimo screenshot degli ultimi 90 secondi, senza cronologia. Solo nelle app che accettano immagini incollate.",
    },
    "values-pt-rBR": {
        "offer_clipboard": "Sugerir texto e imagens copiados",
        "suggestions_note": "Toque em uma sugestão para inseri-la com um espaço. Se ativado, o texto ou a imagem recém-copiados podem ser colados pela barra. Não há histórico nem conteúdo copiado guardado; ficam só uma impressão digital e a hora para o antigo ou já colado não aparecer de novo.",
        "paste_from": "Colar de %1$s",
        "paste_photo": "Foto",
        "paste_image": "Colar imagem",
        "paste_screenshot": "Colar captura de tela",
        "offer_screenshots": "Sugerir capturas recentes",
        "screenshots_note": "Desativado por padrão. Ao ativar, pede permissão de fotos para sugerir apenas sua captura mais recente dos últimos 90 segundos, sem histórico. Só em apps que aceitam imagens coladas.",
    },
    "values-pl": {
        "offer_clipboard": "Proponuj skopiowany tekst i obrazy",
        "suggestions_note": "Dotknij podpowiedzi, aby wstawić ją ze spacją. Po włączeniu tej opcji świeżo skopiowany tekst lub obraz można wkleić z paska. Historia ani skopiowana treść nie są zapisywane; zostaje tylko odcisk i czas, aby stara lub wklejona treść nie pojawiała się ponownie.",
        "paste_from": "Wklej z %1$s",
        "paste_photo": "Zdjęcie",
        "paste_image": "Wklej obraz",
        "paste_screenshot": "Wklej zrzut ekranu",
        "offer_screenshots": "Proponuj świeże zrzuty ekranu",
        "screenshots_note": "Domyślnie wyłączone. Włączenie prosi o dostęp do zdjęć, aby proponować tylko najnowszy zrzut z ostatnich 90 sekund, bez historii. Tylko w aplikacjach przyjmujących wklejane obrazy.",
    },
    "values-nl": {
        "offer_clipboard": "Gekopieerde tekst en afbeeldingen aanbieden",
        "suggestions_note": "Tik op een suggestie om die met een spatie in te voegen. Indien ingeschakeld kan net gekopieerde tekst of een afbeelding vanuit de balk worden geplakt. Er worden geen geschiedenis of gekopieerde inhoud bewaard; alleen een hash en tijd blijven, zodat oud of al geplakt materiaal niet opnieuw verschijnt.",
        "paste_from": "Plakken vanuit %1$s",
        "paste_photo": "Foto",
        "paste_image": "Afbeelding plakken",
        "paste_screenshot": "Screenshot plakken",
        "offer_screenshots": "Recente screenshots aanbieden",
        "screenshots_note": "Standaard uit. Inschakelen vraagt fototoestemming om alleen je nieuwste screenshot van de laatste 90 seconden aan te bieden, zonder geschiedenis. Alleen in apps die geplakte afbeeldingen accepteren.",
    },
}

for folder, values in LOCALES.items():
    path = MAIN / "res" / folder / "strings.xml"
    text = path.read_text(encoding="utf-8")
    original = text
    # Drop the old one-line "Paste: …" label everywhere.
    text = re.sub(r'\s*<string name="paste_preview">.*?</string>', "", text)
    for key in ("offer_clipboard", "suggestions_note"):
        pattern = re.compile(r'(<string name="' + key + r'">).*?(</string>)', re.S)
        if not pattern.search(text):
            raise SystemExit(f"PATCH ANCHOR MISSING in {folder}/strings.xml: {key}")
        text = pattern.sub(lambda m: m.group(1) + '"' + values[key] + '"' + m.group(2), text, count=1)
    additions = "".join(
        f'    <string name="{key}">"{values[key]}"</string>\n'
        for key in ("paste_from", "paste_photo", "paste_image", "paste_screenshot",
                    "offer_screenshots", "screenshots_note")
        if f'name="{key}"' not in text
    )
    if additions:
        if "</resources>" not in text:
            raise SystemExit(f"PATCH ANCHOR MISSING in {folder}/strings.xml: </resources>")
        text = text.replace("</resources>", additions + "</resources>", 1)
    if text != original:
        path.write_text(text, encoding="utf-8")
        changed.append(str(path.relative_to(ROOT)))

# ---------------------------------------------------------------- change 2: delete slider
# Holding delete (or dragging it left) turns its row into a slider with the last
# word already selected: dragging left selects more words, one tick and one
# haptic per word, dragging back right deselects, and releasing deletes the
# selection. With the gesture enabled hold no longer repeats deleting, and the
# tap deletion waits for release so opening the slider never deletes a stray
# character first. With it disabled delete behaves exactly as upstream.

edit(
    view,
    """    default void deleteWord() {
      delete();
    }
""",
    """    default void deleteWord() {
      delete();
    }

    /** Delete-slider gesture started; returns how many words can be selected, 0 if unavailable. */
    default int deleteSlideStart() {
      return 0;
    }

    /** Select that many words before the cursor; false if the field refused the selection. */
    default boolean deleteSlideTo(int words) {
      return false;
    }

    /** Gesture released: delete the selection when committing, otherwise restore the cursor. */
    default void deleteSlideEnd(boolean commit) {}
""",
)
edit(
    view,
    "  private int stripSlot = -1, deleteRepeats;",
    """  private int stripSlot = -1, deleteRepeats;
  // Fork change 2: delete-slider gesture state.
  private float deleteDownX, deleteDownY, deleteLastX, deleteLastY;
  private float deleteThumbX, deleteThumbHome, deleteThumbWidth;
  private RectF deleteRow;
  private boolean deleteDeferred, deleteSlideActive, deleteSlideTried;
  private boolean passwordEditor;
  private int deleteSlideWords, deleteSlideMax;""",
)
edit(
    view,
    """            boolean words = imeMode && !privateEditor && ++deleteRepeats > 14;""",
    """            // Fork change 2: holding delete opens the slider instead of repeating.
            // When it cannot open (no text, existing selection, ...) fall through
            // and repeat exactly as upstream.
            if (deleteGestureEnabled() && !deleteSlideTried && openDeleteSlideFromHold())
              return;
            deleteDeferred = false;
            boolean words = imeMode && !privateEditor && ++deleteRepeats > 14;""",
)
edit(
    view,
    """    for (Key k : keys(page)) {
      boolean down = pressed == k || (popupKey != null && k.label.equals(popupKey));""",
    """    for (Key k : keys(page)) {
      // Fork change 2: while sliding, the whole delete row is the slider track.
      if (deleteSlideActive && Math.abs(k.rect.centerY() - deleteRow.centerY()) < 1) continue;
      boolean down = pressed == k || (popupKey != null && k.label.equals(popupKey));""",
)
edit(
    view,
    """    if (imeMode && privateEditor) {
      c.save();
      c.translate(127.5f, 2436);""",
    """    if (deleteSlideActive) drawDeleteSlider(c, dark);
    if (imeMode && privateEditor) {
      c.save();
      c.translate(127.5f, 2436);""",
    marker="if (deleteSlideActive) drawDeleteSlider(c, dark);",
)
edit(
    view,
    "  /** iPhone-style callout above a pressed character key. */\n"
    "  private void drawKeyPreview(Canvas c, Key k, boolean dark) {",
    '''  /**
   * True only for password fields. The private-editor flag also covers fields that merely ask
   * for no personalized learning (many chat apps), and those must still get the slider.
   */
  public void setPasswordEditor(boolean password) {
    passwordEditor = password;
  }

  private boolean deleteGestureEnabled() {
    return imeMode && !passwordEditor && !emojiSearch && settings.enabled("delete_slider", true);
  }

  /** Starts the slider over the delete row; false when the field cannot select. */
  private boolean startDeleteSlide() {
    deleteSlideTried = true;
    int max = output.deleteSlideStart();
    if (max <= 0) return false;
    deleteSlideMax = max;
    deleteSlideWords = 0;
    deleteSlideActive = true;
    handler.removeCallbacks(repeatDelete);
    float left = pressed.rect.left, right = pressed.rect.right;
    for (Key k : keys(page))
      if (Math.abs(k.rect.centerY() - pressed.rect.centerY()) < 1) {
        left = Math.min(left, k.rect.left);
        right = Math.max(right, k.rect.right);
      }
    deleteRow = new RectF(left, pressed.rect.top, right, pressed.rect.bottom);
    deleteThumbHome = pressed.rect.centerX();
    deleteThumbWidth = pressed.rect.width();
    deleteThumbX = deleteThumbHome;
    return true;
  }

  /** Selects that many words, with one haptic per word gained or lost. */
  private void selectDeleteWords(int words) {
    if (words == deleteSlideWords) return;
    if (!output.deleteSlideTo(words)) {
      // The field refused the selection: fall back to one plain deletion, nothing more.
      output.deleteSlideEnd(false);
      deleteSlideActive = false;
      deleteDeferred = false;
      pressed = null;
      erase();
      if (imeMode) output.shiftCheck();
      invalidate();
      return;
    }
    deleteSlideWords = words;
    if (settings.enabled("haptic", true))
      performHapticFeedback(HapticFeedbackConstants.KEYBOARD_TAP);
  }

  /**
   * Holding delete opens the slider with the last word already selected, deleting
   * nothing yet. The touch anchor shifts left so dragging right from the hold
   * point deselects that word and dragging left selects more, as when dragging
   * the key open. False when the slider cannot open and hold should repeat.
   */
  private boolean openDeleteSlideFromHold() {
    if (pressed == null || !pressed.label.equals("delete") || deleteSlideActive) return false;
    if (!startDeleteSlide()) return false;
    deleteDeferred = false;
    deleteDownX = deleteLastX + 54;
    deleteDownY = deleteLastY;
    deleteThumbX =
        Math.max(deleteRow.left + deleteThumbWidth / 2, deleteThumbHome - 54);
    selectDeleteWords(1);
    invalidate();
    return true;
  }

  /**
   * Dragging delete left past a small threshold also starts the slider; each
   * further 90 units selects one more word, dragging back deselects. Returns
   * true when the move was consumed by the gesture.
   */
  private boolean deleteSlideMove(float x, float y) {
    if (pressed != null && pressed.label.equals("delete")) {
      deleteLastX = x;
      deleteLastY = y;
    }
    if (pressed == null || !pressed.label.equals("delete") || !deleteGestureEnabled())
      return false;
    float dx = x - deleteDownX, dy = y - deleteDownY;
    if (!deleteSlideActive) {
      if (deleteSlideTried || dx > -36 || Math.abs(dx) <= Math.abs(dy)) return false;
      if (!startDeleteSlide()) return false;
    }
    int words = dx > -18 ? 0 : Math.min(deleteSlideMax, 1 + (int) ((-dx - 36) / 90));
    deleteThumbX =
        Math.max(
            deleteRow.left + deleteThumbWidth / 2,
            Math.min(deleteThumbHome, x + deleteThumbHome - deleteDownX));
    selectDeleteWords(words);
    invalidate();
    return true;
  }

  /**
   * The delete row as a ruler track, as in the reference concept: grey track with
   * short and long ticks along its whole length, a soft light-blue fill to the
   * right of the thumb, and a blue thumb with a thin white ring round the icon.
   * The ticks are decoration only; words are still selected one per 90 units.
   */
  private void drawDeleteSlider(Canvas c, boolean dark) {
    RectF row = deleteRow;
    int blue = dark ? 0xff0a84ff : 0xff007aff;
    fill(dark ? 0xff3c3c3e : 0xffd3d4da);
    c.drawRoundRect(row, 26, 26, paint);
    c.save();
    Path clip = new Path();
    clip.addRoundRect(row, 26, 26, Path.Direction.CW);
    c.clipPath(clip);
    fill(dark ? 0xff7ea6cf : 0xffc9e1fc);
    c.drawRect(deleteThumbX, row.top, row.right, row.bottom, paint);
    for (int i = 0; ; i++) {
      float tx = row.left + 36 + i * 36;
      if (tx > row.right - 24) break;
      float half = i % 5 == 0 ? 26 : 14;
      fill(
          tx > deleteThumbX
              ? (dark ? 0xff4f7396 : 0xff8fb8e8)
              : (dark ? 0xff8e8e93 : 0xff9a9ba1));
      c.drawRoundRect(
          new RectF(tx - 1.75f, row.centerY() - half, tx + 1.75f, row.centerY() + half),
          1.75f,
          1.75f,
          paint);
    }
    c.restore();
    RectF thumb =
        new RectF(
            deleteThumbX - deleteThumbWidth / 2,
            row.top,
            deleteThumbX + deleteThumbWidth / 2,
            row.bottom);
    fill(blue);
    paint.setShadowLayer(10, 0, 3, 0x40000000);
    c.drawRoundRect(thumb, 26, 26, paint);
    paint.clearShadowLayer();
    c.save();
    c.translate(deleteThumbX, row.centerY());
    // Thin white ring round the icon, as in the reference concept.
    fill(0xfffffffe);
    paint.setStyle(Paint.Style.STROKE);
    paint.setStrokeWidth(3.5f);
    c.drawCircle(0, 0, 42, paint);
    c.scale(0.78f, 0.78f);
    Path p = new Path();
    p.moveTo(-30, 0);
    p.lineTo(-12, -22);
    p.quadTo(-9, -25, -5, -25);
    p.lineTo(24, -25);
    p.quadTo(31, -25, 31, -18);
    p.lineTo(31, 18);
    p.quadTo(31, 25, 24, 25);
    p.lineTo(-5, 25);
    p.quadTo(-9, 25, -12, 22);
    p.close();
    // 0xfffffffe: pure white on the blue thumb, outside the dark-theme colour mapping.
    fill(0xfffffffe);
    paint.setStyle(Paint.Style.STROKE);
    paint.setStrokeWidth(4.5f);
    paint.setStrokeCap(Paint.Cap.ROUND);
    paint.setStrokeJoin(Paint.Join.ROUND);
    c.drawPath(p, paint);
    c.drawLine(-3, -9, 14, 9, paint);
    c.drawLine(-3, 9, 14, -9, paint);
    c.restore();
  }

  private void cancelDeleteSlide() {
    if (deleteSlideActive) output.deleteSlideEnd(false);
    deleteSlideActive = false;
    deleteDeferred = false;
  }

  /** iPhone-style callout above a pressed character key. */
  private void drawKeyPreview(Canvas c, Key k, boolean dark) {''',
    marker="private void drawDeleteSlider(Canvas c, boolean dark)",
)
edit(
    view,
    """  public void refreshSettings() {
    handler.removeCallbacksAndMessages(null);""",
    """  public void refreshSettings() {
    cancelDeleteSlide();
    handler.removeCallbacksAndMessages(null);""",
)
edit(
    view,
    """      handler.removeCallbacksAndMessages(null);
      if (pressed != null && !longPressed) commit(pressed);""",
    """      handler.removeCallbacksAndMessages(null);
      if (deleteSlideActive) cancelDeleteSlide();
      else if (pressed != null && !longPressed) {
        if (deleteDeferred && pressed.label.equals("delete")) erase();
        deleteDeferred = false;
        commit(pressed);
      }""",
)
edit(
    view,
    """        if (pressed.label.equals("delete")) {
          deleteRepeats = 0;
          erase();
          handler.postDelayed(repeatDelete, settings.number("delete_delay", 380));""",
    """        if (pressed.label.equals("delete")) {
          deleteRepeats = 0;
          deleteDownX = x;
          deleteDownY = y;
          deleteLastX = x;
          deleteLastY = y;
          deleteSlideTried = false;
          // With the slider enabled the tap deletion waits for release and the
          // repeat delay opens the slider, so neither deletes a stray character.
          deleteDeferred = deleteGestureEnabled();
          if (!deleteDeferred) erase();
          handler.postDelayed(repeatDelete, settings.number("delete_delay", 380));""",
)
edit(
    view,
    """      } else if (slidingText && !longPressed) {""",
    """      } else if (deleteSlideMove(x, y)) {
        // consumed by the delete-slider gesture
      } else if (slidingText && !longPressed) {""",
)
edit(
    view,
    """      } else if (pressed != null && !longPressed) commit(pressed);
      boolean deleted = pressed != null && pressed.label.equals("delete");""",
    """      } else if (deleteSlideActive) {
        output.deleteSlideEnd(true);
        deleteSlideActive = false;
        deleteDeferred = false;
      } else if (pressed != null && !longPressed) {
        if (deleteDeferred && pressed.label.equals("delete")) erase();
        deleteDeferred = false;
        commit(pressed);
      } else deleteDeferred = false;
      boolean deleted = pressed != null && pressed.label.equals("delete");""",
)
edit(
    view,
    """    if (action == MotionEvent.ACTION_CANCEL) {
      handler.removeCallbacksAndMessages(null);""",
    """    if (action == MotionEvent.ACTION_CANCEL) {
      cancelDeleteSlide();
      handler.removeCallbacksAndMessages(null);""",
)
edit(
    view,
    """  protected void onDetachedFromWindow() {
    settings.prefs.unregisterOnSharedPreferenceChangeListener(settingsListener);""",
    """  protected void onDetachedFromWindow() {
    cancelDeleteSlide();
    settings.prefs.unregisterOnSharedPreferenceChangeListener(settingsListener);""",
)

# Service side: word boundaries before the cursor, selection, delete on release.
edit(
    service,
    """          EnterKey.primary(info == null ? 0 : info.imeOptions, searching));
      refreshStrip();""",
    """          EnterKey.primary(info == null ? 0 : info.imeOptions, searching));
      // Fork change 2: only real password fields lose the delete slider; fields that
      // merely ask for no personalized learning (privateEditor) keep it.
      keyboard.setPasswordEditor(info != null && isSensitive(info));
      refreshStrip();""",
)
edit(
    service,
    "  private boolean inputViewActive;",
    """  private boolean inputViewActive;
  // Fork change 2: delete-slider selection state. Blind mode is for fields that will
  // not report the cursor or accept a selection: the slider still shows and counts
  // words, and releasing deletes them without anything being marked on screen.
  private int slideCursor = -1, slideWords;
  private int[] slideLengths = new int[0];
  private boolean slideBlind;""",
)
edit(
    service,
    """  @Override
  public void shiftCheck() {""",
    '''  /** Word lengths before the cursor, cumulative from the last word backwards. */
  private int[] slideWordLengths(String value) {
    java.util.List<Integer> lengths = new java.util.ArrayList<>();
    int end = value.length();
    while (end > 0 && lengths.size() < 24) {
      int start = end;
      while (start > 0
          && Character.isWhitespace(value.charAt(start - 1))
          && value.charAt(start - 1) != '\\n') start--;
      int word = start;
      while (word > 0 && Character.isLetterOrDigit(value.codePointBefore(word)))
        word = value.offsetByCodePoints(word, -1);
      if (word == start) {
        // Punctuation, newline or emoji: one grapheme step, never across a word.
        if (start == 0) break;
        word = removeLast(value.substring(0, start)).length();
      }
      if (word == end) break;
      lengths.add(value.length() - word);
      end = word;
    }
    return lengths.stream().mapToInt(Integer::intValue).toArray();
  }

  /** Absolute cursor position, or -1 when the field will not report it. */
  private int slideCursorPosition(InputConnection ic) {
    SurroundingText surrounding = ic.getSurroundingText(0, 0, 0);
    if (surrounding != null
        && surrounding.getOffset() >= 0
        && surrounding.getSelectionStart() == surrounding.getSelectionEnd())
      return surrounding.getOffset() + surrounding.getSelectionEnd();
    ExtractedText extracted = ic.getExtractedText(new ExtractedTextRequest(), 0);
    if (extracted != null
        && extracted.text != null
        && extracted.selectionStart >= 0
        && extracted.selectionStart == extracted.selectionEnd
        && extracted.selectionEnd <= extracted.text.length())
      return extracted.startOffset + extracted.selectionEnd;
    return -1;
  }

  /**
   * Fork change 2: prepares word-by-word deletion before the cursor. Returns how many words
   * can be marked, or 0 when unavailable (search, password, existing selection, no text).
   * Fields that will not report the cursor or accept a selection still get the slider in
   * blind mode: it shows and counts words, and releasing deletes them unmarked. The
   * composition is finished first so the word in progress is never corrupted.
   */
  @Override
  public int deleteSlideStart() {
    endDictation();
    slideCursor = -1;
    slideWords = 0;
    slideLengths = new int[0];
    slideBlind = false;
    if (searching || sensitive || !settings.enabled("delete_slider", true)) return 0;
    InputConnection ic = getCurrentInputConnection();
    if (ic == null) return 0;
    CharSequence selected = ic.getSelectedText(0);
    if (selected != null && selected.length() > 0) return 0;
    composition.finish();
    CharSequence before = ic.getTextBeforeCursor(4096, 0);
    if (before != null && before.length() == 0) return 0;
    if (before == null) {
      // The field will not show its text either: count words by the drag alone and
      // delete them with word-delete key events on release, never more than dragged.
      slideBlind = true;
      return 12;
    }
    slideLengths = slideWordLengths(before.toString());
    if (slideLengths.length == 0) return 0;
    int cursor = slideCursorPosition(ic);
    if (cursor >= slideLengths[slideLengths.length - 1]) {
      slideCursor = cursor;
    } else {
      slideBlind = true;
    }
    return slideLengths.length;
  }

  @Override
  public boolean deleteSlideTo(int words) {
    InputConnection ic = getCurrentInputConnection();
    if (ic == null) return false;
    int max = slideLengths.length == 0 ? 12 : slideLengths.length;
    int clamped = Math.max(0, Math.min(words, max));
    if (slideBlind) {
      slideWords = clamped;
      return true;
    }
    if (slideCursor < 0) return false;
    int length = clamped == 0 ? 0 : slideLengths[clamped - 1];
    if (ic.setSelection(slideCursor - length, slideCursor)) {
      slideWords = clamped;
      return true;
    }
    // The field refused the selection: keep the slider, delete unmarked on release.
    slideBlind = true;
    slideWords = clamped;
    return true;
  }

  /** One word-delete key event, for fields that accept nothing else. */
  private void slideWordDeleteKey(InputConnection ic) {
    ic.sendKeyEvent(
        new KeyEvent(0, 0, KeyEvent.ACTION_DOWN, KeyEvent.KEYCODE_DEL, 0, KeyEvent.META_CTRL_ON));
    ic.sendKeyEvent(
        new KeyEvent(0, 0, KeyEvent.ACTION_UP, KeyEvent.KEYCODE_DEL, 0, KeyEvent.META_CTRL_ON));
  }

  @Override
  public void deleteSlideEnd(boolean commit) {
    InputConnection ic = getCurrentInputConnection();
    if (ic != null && commit && slideWords > 0) {
      if (!slideBlind && slideCursor >= 0) {
        ic.commitText("", 1);
      } else if (slideLengths.length > 0) {
        // Re-read before deleting so only the dragged words, as they stand now, go.
        CharSequence before = ic.getTextBeforeCursor(4096, 0);
        int[] fresh = before == null ? new int[0] : slideWordLengths(before.toString());
        int words = Math.min(slideWords, fresh.length);
        if (words == 0 || !ic.deleteSurroundingText(fresh[words - 1], 0))
          for (int i = 0; i < slideWords; i++) slideWordDeleteKey(ic);
      } else {
        for (int i = 0; i < slideWords; i++) slideWordDeleteKey(ic);
      }
    } else if (ic != null && !slideBlind && slideCursor >= 0) {
      ic.setSelection(slideCursor, slideCursor);
    }
    slideCursor = -1;
    slideWords = 0;
    slideLengths = new int[0];
    slideBlind = false;
    updateShift();
    refreshStrip();
  }

  @Override
  public void shiftCheck() {''',
)

# Setting, in the same correction section as the change 1 toggles, on by default.
edit(
    settings,
    """    note(
        getString(R.string.screenshots_note));""",
    """    note(
        getString(R.string.screenshots_note));
    toggle(getString(R.string.delete_slider), "delete_slider", true);
    note(
        getString(R.string.delete_slider_note));""",
)

SLIDER_LOCALES = {
    "values": {
        "delete_slider": "Delete slider",
        "delete_slider_note": "Hold the delete key to open a slider with the last word selected, drag left or right to adjust how many words are marked, and release to delete them. Tapping still deletes one character.",
    },
    "values-es": {
        "delete_slider": "Deslizador de borrado",
        "delete_slider_note": "Mantén pulsada la tecla de borrar para abrir un deslizador con la última palabra seleccionada, arrastra a izquierda o derecha para ajustar cuántas palabras se marcan y suelta para borrarlas. Tocar sigue borrando un carácter.",
    },
    "values-hu": {
        "delete_slider": "Törlőcsúszka",
        "delete_slider_note": "Tartsd nyomva a törlőbillentyűt a csúszka megnyitásához az utolsó szó kijelölésével, húzd balra vagy jobbra a kijelölt szavak számának állításához, és engedd el a törléshez. A koppintás továbbra is egy karaktert töröl.",
    },
    "values-de": {
        "delete_slider": "Lösch-Schieberegler",
        "delete_slider_note": "Halte die Löschtaste gedrückt, um einen Schieberegler mit dem letzten Wort markiert zu öffnen, ziehe nach links oder rechts, um die Anzahl der markierten Wörter anzupassen, und lasse los, um sie zu löschen. Tippen löscht weiterhin ein Zeichen.",
    },
    "values-fr": {
        "delete_slider": "Curseur d’effacement",
        "delete_slider_note": "Maintenez la touche d’effacement pour ouvrir un curseur avec le dernier mot sélectionné, glissez vers la gauche ou la droite pour ajuster le nombre de mots marqués, puis relâchez pour les effacer. Toucher efface toujours un caractère.",
    },
    "values-it": {
        "delete_slider": "Cursore di cancellazione",
        "delete_slider_note": "Tieni premuto il tasto di cancellazione per aprire un cursore con l’ultima parola selezionata, trascina a sinistra o a destra per regolare quante parole sono marcate e rilascia per cancellarle. Il tocco cancella ancora un carattere.",
    },
    "values-pt-rBR": {
        "delete_slider": "Deslizador de exclusão",
        "delete_slider_note": "Segure a tecla de apagar para abrir um deslizador com a última palavra selecionada, arraste para a esquerda ou para a direita para ajustar quantas palavras estão marcadas e solte para apagá-las. Tocar continua apagando um caractere.",
    },
    "values-pl": {
        "delete_slider": "Suwak usuwania",
        "delete_slider_note": "Przytrzymaj klawisz usuwania, aby otworzyć suwak z zaznaczonym ostatnim słowem, przeciągnij w lewo lub w prawo, aby dostosować liczbę zaznaczonych słów, i zwolnij, aby je usunąć. Dotknięcie nadal usuwa jeden znak.",
    },
    "values-nl": {
        "delete_slider": "Verwijder-schuifregelaar",
        "delete_slider_note": "Houd de verwijdertoets ingedrukt om een schuifregelaar te openen met het laatste woord geselecteerd, sleep naar links of rechts om het aantal gemarkeerde woorden aan te passen en laat los om ze te verwijderen. Tikken verwijdert nog steeds één teken.",
    },
}

for folder, values in SLIDER_LOCALES.items():
    path = MAIN / "res" / folder / "strings.xml"
    text = path.read_text(encoding="utf-8")
    additions = "".join(
        f'    <string name="{key}">"{values[key]}"</string>\n'
        for key in ("delete_slider", "delete_slider_note")
        if f'name="{key}"' not in text
    )
    if additions:
        if "</resources>" not in text:
            raise SystemExit(f"PATCH ANCHOR MISSING in {folder}/strings.xml: </resources>")
        path.write_text(text.replace("</resources>", additions + "</resources>", 1), encoding="utf-8")
        changed.append(str(path.relative_to(ROOT)))


# ---------------------------------------------------------------- change 3: next word
# Without a word in progress (opening the keyboard, empty field, after a space)
# the strip offers three likely next words, as on iOS: sentence starters when
# the field is empty or a sentence just ended, otherwise fixed frequent pairs
# for the typing language. The lists are built in, per language, and nothing
# is learned or stored. While a word is being typed the completion/correction
# suggestions keep the strip, and a paste offer keeps it too. Only real
# password fields and emoji search lose it; fields that merely ask for no
# personalized learning (Muse) keep it, because generic lists learn nothing.


def write_new(path, content):
    if path.exists():
        if path.read_text(encoding="utf-8") == content:
            return
        raise SystemExit(f"PATCH FILE CONFLICT: {path.relative_to(ROOT)} already differs")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    changed.append(str(path.relative_to(ROOT)))


NEXT_WORDS_JAVA = '''// SPDX-License-Identifier: GPL-3.0-only
package hu.keyboard.proof;

import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;

/**
 * Fork change 3: next-word suggestions from fixed frequent-word lists, one per
 * typing language. Nothing is learned from the user and nothing is stored;
 * the previous word only selects a list entry for this one suggestion.
 */
final class NextWords {
  // Per language: code, sentence starters, then previous=next,next entries
  // separated by semicolons. "*" pads short entries with frequent connectors.
  private static final String[] DATA = {
    "es\\thola,vale,gracias\\t"
        + "hola=qué,buenas,perdona;vale=gracias,perfecto,mañana;gracias=por,otra,vez;"
        + "por=favor,la,el;favor=gracias,vale,perfecto;bueno=pues,vale,gracias;perfecto=gracias,vale,entonces;"
        + "sí=claro,vale,gracias;si=quieres,puedes,no;no=sé,gracias,pasa;sé=que,lo,si;"
        + "puedo=ir,hacer,ayudarte;puedes=venir,decirme,ayudarme;quiero=que,ver,ir;"
        + "quieres=que,venir,hablar;vamos=a,ver,hablar;voy=a,para,con;vas=a,mañana,hoy;"
        + "estoy=bien,en,de;estás=bien,en,de;está=bien,en,de;es=que,verdad,mejor;"
        + "son=las,los,muy;muy=bien,bueno,gracias;bien=gracias,y,vale;mal=no,gracias,pero;"
        + "de=la,el,acuerdo;la=verdad,casa,gente;el=otro,día,que;los=dos,ojos,demás;"
        + "las=dos,gracias,cosas;un=poco,momento,día;una=vez,cosa,pregunta;"
        + "que=sí,no,tal;qué=tal,pasa,haces;tal=vez,como,que;como=quieras,estás,siempre;"
        + "cómo=estás,va,quieres;cuando=puedas,quieras,sea;cuándo=vienes,puedes,quieres;"
        + "donde=estás,está,quieras;dónde=estás,está,vamos;con=el,la,los;"
        + "sin=problema,embargo,prisa;para=que,mañana,ti;pero=no,sí,bueno;porque=no,sí,es;"
        + "a=ver,la,las;en=casa,la,el;al=final,menos,principio;del=todo,día,final;"
        + "lo=siento,que,mejor;me=gusta,parece,encanta;te=quiero,llamo,escribo;"
        + "se=puede,ve,nota;nos=vemos,llamamos,vamos;ya=está,vale,lo;"
        + "todavía=no,sí,estoy;siempre=que,lo,me;nunca=más,se,lo;todo=bien,el,lo;"
        + "nada=más,gracias,mal;algo=más,que,para;más=tarde,gracias,que;menos=mal,que,de;"
        + "poco=a,más,antes;mucho=gracias,mejor,más;mejor=que,ahora,mañana;"
        + "antes=de,que,lo;después=de,lo,hablamos;luego=te,lo,hablamos;"
        + "pronto=nos,hablamos,te;hoy=no,sí,por;mañana=por,sí,no;ahora=mismo,no,sí;"
        + "perdona=por,pero,gracias;disculpa=por,pero,gracias;siento=mucho,lo,pero;"
        + "claro=que,sí,gracias;feliz=cumpleaños,navidad,año;buenas=noches,tardes,gracias;"
        + "buenos=días,gracias,vale;oye=perdona,qué,mira;mira=esto,qué,aquí;espera=un,que,por;"
        + "dime=qué,si,cuando;llámame=cuando,por,mañana;escríbeme=cuando,por,mañana;"
        + "ven=a,cuando,mañana;vienes=mañana,hoy,cuando;hablar=contigo,con,de;"
        + "hablamos=mañana,luego,cuando;vemos=mañana,luego,pronto;yo=también,no,sí;"
        + "tú=también,qué,puedes;también=yo,me,puedes;muchas=gracias,veces,cosas;ejemplo=de,como,que;"
        + "acuerdo=con,vale;verdad=que,es;casa=de,en;vez=que,por;cosa=que,es;"
        + "entonces=qué,vale,mañana;pues=sí,no,vale;*=que,de,y",
    "en\\tI,thanks,hello\\t"
        + "i=am,will,can;thanks=for,so,again;hello=there,thanks,how;thank=you,goodness,heavens;"
        + "you=are,can,will;are=you,there,ready;can=you,i,we;will=be,do,see;"
        + "do=you,not,we;not=sure,yet,now;sure=thing,thanks,will;okay=thanks,sure,see;"
        + "yes=please,thanks,sure;no=thanks,worries,problem;please=let,send,call;"
        + "let=me,us,know;know=what,that,how;what=about,time,do;when=are,do,you;"
        + "where=are,is,do;how=are,is,about;why=not,do,is;who=is,are,knows;"
        + "the=best,first,other;a=little,lot,bit;an=hour,idea,email;and=then,also,i;"
        + "but=i,you,not;so=much,far,good;very=much,good,well;much=better,more,thanks;"
        + "more=than,about,soon;soon=as,possible,please;later=on,today,thanks;today=at,is,please;"
        + "tomorrow=morning,at,is;morning=all,thanks;night=all,thanks;"
        + "good=morning,night,luck;great=thanks,idea,news;perfect=thanks,see,sounds;"
        + "sounds=good,great,perfect;see=you,what,if;talk=soon,later,to;"
        + "call=me,you,when;text=me,you,when;send=me,it,you;come=over,here,back;"
        + "go=to,home,ahead;going=to,home,well;want=to,a,some;need=to,a,some;"
        + "like=to,it,that;love=it,you,that;sorry=about,for,that;"
        + "happy=birthday,to,for;for=the,you,me;with=you,me,the;without=you,me,a;"
        + "about=it,that,the;at=home,the,work;in=the,a,my;on=my,the,a;"
        + "to=you,me,the;from=me,you,home;of=course,the,us;course=thanks,yes,please;"
        + "problem=thanks,at,all;*=the,to,and",
    "hu\\tszia,köszönöm,igen\\t"
        + "szia=hogy,köszönöm,mi;köszönöm=szépen,hogy,a;igen=persze,köszönöm,rendben;"
        + "persze=hogy,köszönöm,rendben;hogy=vagy,van,hívnak;vagy=jól,otthon,kész;"
        + "jól=vagyok,köszönöm,van;én=vagyok,nem,is;vagyok=jól,otthon,kész;"
        + "nem=tudom,tudok,akarok;tudom=hogy,mi,hol;tudok=menni,segíteni,beszélni;"
        + "akarok=menni,látni,beszélni;te=vagy,tudsz,akarsz;tudsz=jönni,segíteni,beszélni;"
        + "akarsz=jönni,beszélni,hogy;mi=újság,beszélünk,találkozunk;"
        + "beszélünk=holnap,később,amikor;találkozunk=holnap,később,hamarosan;"
        + "rendben=köszönöm,akkor,van;akkor=holnap,beszélünk,szia;"
        + "nagyon=jól,szépen,köszönöm;szépen=kérlek,köszönöm;kérlek=szépen,hogy,segíts;"
        + "bocsánat=de,köszönöm,érte;sajnálom=nagyon,de,köszönöm;"
        + "sok=szerencsét,sikert,boldogságot;boldog=születésnapot,karácsonyt,új;"
        + "szép=napot,estét,hétvégét;jó=reggelt,estét,éjt;"
        + "mikor=tudsz,akarsz,jössz;hol=vagy,van,voltál;miért=nem,igen,te;"
        + "ki=van,jön,tudja;és=akkor,én,te;de=én,te,nem;mert=nem,igen,az;"
        + "is=én,te,nagyon;veled=beszélni,találkozni,holnap;neked=köszönöm,szólok;"
        + "nekem=jó,segítesz,szólj;ma=nem,igen,este;holnap=reggel,beszélünk,találkozunk;"
        + "később=beszélünk,találkozunk,köszönöm;hamarosan=beszélünk,találkozunk,köszönöm;"
        + "már=kész,tudom,köszönöm;még=nem,egyszer,van;mindig=köszönöm,hogy,van;"
        + "soha=többé,nem,volt;több=idő,mint,nem;kicsit=később,többet;"
        + "hívj=fel,amikor,holnap;írj=nekem,amikor,holnap;gyere=holnap,amikor,hozzám;"
        + "beszélni=veled,holnap,később;*=és,hogy,nem",
    "de\\tich,hallo,danke\\t"
        + "ich=bin,habe,werde;hallo=und,danke,wie;danke=für,schön,dir;"
        + "bin=da,fertig,gleich;habe=keine,dir,es;werde=ich,dir,es;"
        + "du=bist,kannst,hast;bist=du,da,fertig;kannst=du,mir,kommen;"
        + "hast=du,Zeit,es;wir=sehen,sprechen,kommen;sehen=uns,gleich,morgen;"
        + "sprechen=wir,morgen,später;ja=gerne,danke,genau;nein=danke,leider,nicht;"
        + "nicht=so,mehr,schlimm;leider=nicht,heute,keine;gerne=geschehen,danke,bitte;"
        + "genau=so,richtig,danke;gut=so,danke,gemacht;sehr=gut,schön,viel;"
        + "schön=dass,zu,danke;viel=Glück,Erfolg,Spaß;alles=Gute,Liebe,okay;"
        + "morgen=früh,um,wir;heute=Abend,noch,nicht;später=noch,gern,danke;"
        + "gleich=da,fertig,zurück;bald=wieder,sehen,sprechen;wie=geht,heißt,viel;"
        + "geht=es,dir,gut;was=machst,gibt,ist;wann=kommst,kannst,geht;"
        + "wo=bist,ist,warst;warum=nicht,denn,ist;wer=ist,kommt,weiß;"
        + "der=andere,erste,beste;die=anderen,ersten,besten;das=ist,war,geht;"
        + "ein=bisschen,wenig,paar;eine=Stunde,Frage,Idee;und=dann,auch,ich;"
        + "aber=ich,du,nicht;mit=dir,mir,dem;ohne=dich,mich,Problem;"
        + "für=dich,mich,heute;von=mir,dir,zuhause;zu=Hause,dir,mir;"
        + "in=der,dem,einer;am=besten,Morgen,Abend;im=Moment,Auto,Büro;"
        + "zum=Beispiel,Glück,Geburtstag;bitte=sehr,danke,schön;"
        + "entschuldigung=bitte,aber,danke;tut=mir,leid,bitte;mir=leid,gut,bitte;"
        + "leid=dass,aber,danke;*=und,ich,das",
    "fr\\tje,bonjour,merci\\t"
        + "je=suis,vais,ne;bonjour=et,merci,comment;merci=beaucoup,pour,d'avance;"
        + "suis=désolé,chez,en;vais=bien,chez,voir;ne=pas,sais,peux;"
        + "pas=de,encore,grave;sais=pas,que,si;peux=tu,venir,m'aider;"
        + "tu=es,peux,vas;es=tu,là,prêt;vas=tu,bien,chez;nous=parlons,verrons,allons;"
        + "on=se,va,parle;se=voit,parle,retrouve;oui=merci,bien,sûr;"
        + "non=merci,pas,encore;bien=sûr,merci,chez;sûr=que,merci;"
        + "d'accord=merci,avec,pour;comment=vas,allez,ça;ça=va,marche,ira;"
        + "va=bien,chez,voir;quand=tu,est,viens;où=es,est,vas;"
        + "pourquoi=pas,tu,est;qui=est,peut,veut;quoi=de,faire,alors;"
        + "de=rien,la,le;rien=merci,du,à;la=maison,vérité,prochaine;"
        + "le=temps,week-end,matin;les=autres,gens,deux;un=peu,moment,instant;"
        + "une=fois,question,idée;peu=plus,tard,près;plus=tard,que,de;"
        + "avec=toi,moi,plaisir;sans=problème,toi,moi;pour=toi,moi,demain;"
        + "mais=oui,non,je;parce=que,oui,non;que=tu,je,ça;aujourd'hui=je,tu,il;"
        + "demain=matin,soir,on;matin=merci,on,je;soir=on,je,tu;"
        + "bientôt=on,je,à;déjà=merci,fait,vu;encore=merci,une,pas;"
        + "toujours=merci,pas,chez;jamais=plus,vu,chez;désolé=pour,mais,merci;"
        + "pardon=mais,merci,pour;s'il=te,vous,plaît;plaît=merci,beaucoup,alors;"
        + "joyeux=anniversaire,noël;bonne=journée,soirée,nuit;"
        + "bon=week-end,appétit,courage;appelle=moi,quand,demain;"
        + "écris=moi,quand,demain;viens=chez,demain,quand;parle=avec,demain,plus;"
        + "parler=avec,demain,plus;*=de,je,et",
    "it\\tciao,grazie,sì\\t"
        + "ciao=come,grazie,ci;grazie=mille,per,di;sì=certo,grazie,va;"
        + "certo=che,grazie,sì;come=stai,va,vuoi;stai=bene,a,casa;va=bene,di,così;"
        + "bene=grazie,e,così;io=sono,vado,non;sono=a,di,contento;vado=a,casa,via;"
        + "tu=sei,puoi,vuoi;sei=a,pronto,libero;puoi=venire,chiamarmi,aiutarmi;"
        + "vuoi=che,venire,parlare;noi=ci,parliamo,vediamo;ci=vediamo,sentiamo,parliamo;"
        + "vediamo=domani,dopo,presto;parliamo=domani,dopo,quando;"
        + "sentiamo=domani,dopo,presto;no=grazie,so,posso;non=so,posso,voglio;"
        + "so=che,se,come;posso=venire,fare,aiutarti;voglio=che,vedere,andare;"
        + "molto=bene,grazie,meglio;meglio=così,domani,adesso;adesso=non,sì,ci;"
        + "oggi=non,sì,ci;domani=mattina,ci,ti;mattina=ci,ti,grazie;"
        + "dopo=ci,ti,parliamo;presto=ci,ti,grazie;già=fatto,grazie,detto;"
        + "ancora=grazie,una,non;sempre=grazie,che,ci;mai=più,visto,stato;"
        + "di=nuovo,che,accordo;nuovo=grazie,ci,di;che=sì,no,cosa;"
        + "cosa=fai,dici,vuoi;quando=puoi,vuoi,sei;dove=sei,è,vuoi;"
        + "perché=no,sì,non;chi=è,può,vuole;con=te,me,piacere;"
        + "senza=problema,te,me;per=favore,te,domani;favore=grazie,puoi;"
        + "ma=sì,no,io;anche=io,tu,me;pure=tu,io,grazie;scusa=ma,per,grazie;"
        + "mi=dispiace,piace,sembra;dispiace=molto,ma,grazie;"
        + "piace=molto,anche,grazie;auguri=di,per,grazie;"
        + "buon=compleanno,viaggio,appetito;buona=giornata,serata,notte;"
        + "chiamami=quando,domani,per;scrivimi=quando,domani,per;"
        + "vieni=a,domani,quando;parlare=con,domani,dopo;*=che,di,e",
    "pt\\toi,obrigado,sim\\t"
        + "oi=tudo,obrigado,como;obrigado=por,muito,pela;sim=claro,obrigado,pode;"
        + "claro=que,obrigado,pode;tudo=bem,certo,obrigado;bem=obrigado,e,você;"
        + "como=você,está,vai;você=está,pode,quer;está=bem,em,de;"
        + "pode=vir,me,ser;quer=que,vir,falar;eu=estou,vou,não;"
        + "estou=bem,em,de;vou=para,a,com;nós=nos,falamos,vemos;"
        + "nos=vemos,falamos,ligamos;vemos=amanhã,depois,logo;"
        + "falamos=amanhã,depois,quando;ligamos=amanhã,depois,quando;"
        + "não=sei,posso,quero;sei=que,se,como;posso=ir,fazer,ajudar;"
        + "quero=que,ver,ir;muito=obrigado,bem,melhor;melhor=assim,amanhã,agora;"
        + "agora=não,sim,a;hoje=não,sim,à;amanhã=de,cedo,a;"
        + "depois=a,te,falamos;logo=mais,te,falamos;já=está,foi,sei;"
        + "ainda=não,sim,estou;sempre=que,obrigado,a;nunca=mais,vi,fui;"
        + "de=novo,que,acordo;novo=obrigado,a,de;que=sim,não,tal;tal=vez,como,que;"
        + "quando=puder,quiser,for;onde=você,está,quer;por=favor,isso,exemplo;"
        + "favor=obrigado,pode;exemplo=obrigado,assim,que;com=você,certeza,calma;"
        + "sem=problema,pressa,você;para=você,amanhã,que;mas=sim,não,eu;"
        + "porque=não,sim,é;também=eu,você,quero;desculpa=mas,por,obrigado;"
        + "sinto=muito,mas,obrigado;parabéns=para,por,obrigado;"
        + "feliz=aniversário,natal,ano;bom=dia,fim,descanso;boa=noite,tarde,sorte;"
        + "me=liga,chama,escreve;liga=quando,amanhã,para;chama=quando,amanhã,para;"
        + "vem=aqui,amanhã,quando;falar=com,amanhã,depois;*=que,de,e",
    "pl\\tja,cześć,dziękuję\\t"
        + "ja=jestem,nie,też;cześć=jak,dziękuję,co;dziękuję=bardzo,za,ci;"
        + "jestem=w,już,gotowy;nie=wiem,mogę,chcę;wiem=że,czy,jak;"
        + "mogę=przyjść,zrobić,pomóc;chcę=żeby,zobaczyć,jechać;"
        + "ty=jesteś,możesz,chcesz;jesteś=w,gotowy,wolny;"
        + "możesz=przyjść,zadzwonić,pomóc;chcesz=żeby,przyjść,porozmawiać;"
        + "my=się,porozmawiamy,zobaczymy;się=zobaczymy,usłyszymy,spotkamy;"
        + "zobaczymy=jutro,później,wkrótce;porozmawiamy=jutro,później,kiedy;"
        + "tak=oczywiście,dziękuję,dobrze;oczywiście=że,dziękuję,tak;"
        + "dobrze=dziękuję,i,tak;bardzo=dobrze,dziękuję,proszę;"
        + "proszę=bardzo,dziękuję,o;jak=się,masz,leci;co=słychać,robisz,chcesz;"
        + "kiedy=możesz,chcesz,będziesz;gdzie=jesteś,jest,chcesz;"
        + "dlaczego=nie,tak,ty;kto=jest,może,chce;że=tak,nie,ty;"
        + "czy=możesz,chcesz,jesteś;z=tobą,mną,przyjemnością;"
        + "bez=problemu,ciebie,mnie;dla=ciebie,mnie,jutra;ale=tak,nie,ja;"
        + "bo=nie,tak,jest;też=ja,ty,chcę;dzisiaj=nie,tak,wieczorem;"
        + "jutro=rano,się,ci;później=się,ci,porozmawiamy;"
        + "wkrótce=się,ci,dziękuję;już=jestem,wiem,dziękuję;"
        + "jeszcze=nie,tak,raz;zawsze=dziękuję,że,się;nigdy=więcej,nie,się;"
        + "więcej=czasu,nie,niż;trochę=później,więcej,czasu;"
        + "przepraszam=ale,za,dziękuję;przykro=mi,ale,dziękuję;"
        + "mi=przykro,dobrze,się;wszystkiego=najlepszego,dobrego,dużo;"
        + "najlepszego=z,okazji,dziękuję;miłego=dnia,wieczoru,weekendu;"
        + "dobrego=dnia,wieczoru,weekendu;zadzwoń=kiedy,jutro,do;"
        + "napisz=kiedy,jutro,do;przyjdź=jutro,kiedy,do;"
        + "porozmawiać=z,jutro,później;*=i,że,nie",
    "nl\\tik,hoi,bedankt\\t"
        + "ik=ben,heb,ga;hoi=hoe,bedankt,alles;bedankt=voor,alvast,je;"
        + "ben=ik,er,klaar;heb=ik,geen,je;ga=ik,naar,met;je=bent,kunt,wilt;"
        + "bent=je,er,klaar;kunt=je,komen,me;wilt=je,dat,komen;"
        + "wij=zien,spreken,komen;we=zien,spreken,komen;"
        + "zien=elkaar,morgen,snel;spreken=elkaar,morgen,later;"
        + "elkaar=morgen,snel,spreken;ja=graag,bedankt,zeker;"
        + "nee=bedankt,helaas,niet;niet=zo,meer,erg;helaas=niet,vandaag,geen;"
        + "graag=gedaan,bedankt,zeker;zeker=weten,bedankt;goed=zo,bedankt,gedaan;"
        + "heel=goed,erg,veel;veel=geluk,succes,plezier;geluk=gewenst,ermee,bedankt;"
        + "alles=goed,oké,wel;oké=bedankt,zie,spreek;prima=bedankt,zie,spreek;"
        + "hoe=gaat,is,laat;gaat=het,goed,je;het=gaat,is,komt;"
        + "wat=doe,zeg,wil;wanneer=kom,kun,ga;waar=ben,is,was;"
        + "waarom=niet,dan,is;wie=is,komt,weet;dat=ik,je,het;"
        + "met=je,mij,plezier;zonder=probleem,jou,mij;voor=je,mij,morgen;"
        + "maar=ik,je,niet;omdat=ik,het,niet;ook=ik,je,wil;"
        + "vandaag=niet,wel,avond;morgen=ochtend,zien,spreken;"
        + "later=nog,graag,bedankt;snel=weer,zien,spreken;"
        + "al=bedankt,gedaan,gezien;nog=niet,even,een;altijd=bedankt,wel,er;"
        + "nooit=meer,gezien,geweest;meer=tijd,dan,niet;even=wachten,kijken,geduld;"
        + "sorry=maar,voor,bedankt;spijt=me,maar,bedankt;me=spijt,goed,even;"
        + "gefeliciteerd=met,bedankt,alvast;fijne=dag,avond,weekend;"
        + "goede=morgen,avond,reis;bel=me,wanneer,morgen;"
        + "schrijf=me,wanneer,morgen;kom=morgen,wanneer,langs;"
        + "praten=met,morgen,later;*=en,ik,het",
  };

  private static Map<String, Map<String, List<String>>> parsed;

  private NextWords() {}

  /**
   * Previous word for proposals from the text before the cursor: "" when a
   * sentence is starting, the last finished word after a space or comma, or
   * null mid-word and after a number, where completions own the strip. The
   * trailing space matters: "Hola " is finished, "Hola" is still being typed.
   */
  static String context(String before) {
    if (before == null || before.isEmpty()) return "";
    int end = before.length();
    boolean separated = false;
    while (end > 0) {
      char c = before.charAt(end - 1);
      if (c == '\\n') return "";
      if (c != ' ' && c != '\\t') break;
      separated = true;
      end--;
    }
    if (end == 0) return "";
    char last = before.charAt(end - 1);
    if (Character.isDigit(last)) return null;
    if (Character.isLetter(last))
      return separated ? previousWord(before.substring(0, end)) : null;
    if (last == '.' || last == '!' || last == '?' || last == '…'
        || last == '¿' || last == '¡' || last == '"' || last == '«' || last == '(')
      return "";
    return previousWord(before.substring(0, end));
  }

  /** Last word in {@code before}, keeping inner apostrophes and hyphens. */
  private static String previousWord(String before) {
    int end = before.length();
    while (end > 0 && !Character.isLetter(before.codePointBefore(end)))
      end = before.offsetByCodePoints(end, -1);
    int start = end;
    while (start > 0) {
      int cp = before.codePointBefore(start);
      if (!Character.isLetter(cp) && cp != 0x27 && cp != '’' && cp != '-') break;
      start = before.offsetByCodePoints(start, -1);
    }
    while (start < end && !Character.isLetter(before.codePointAt(start)))
      start = before.offsetByCodePoints(start, 1);
    return before.substring(start, end);
  }

  /** Three proposals; {@code previous} empty means a sentence is starting. */
  static List<String> suggest(String language, String previous, boolean capitalize) {
    Map<String, List<String>> words = data().getOrDefault(language, data().get("en"));
    List<String> result = new ArrayList<>();
    if (previous == null || previous.isEmpty()) add(result, words.get(""));
    else {
      add(result, words.get(previous.toLowerCase(Locale.ROOT)));
      add(result, words.get("*"));
      add(result, words.get(""));
    }
    if (!capitalize) return result;
    List<String> capped = new ArrayList<>(result.size());
    for (String word : result) capped.add(capitalize(word));
    return capped;
  }

  private static void add(List<String> result, List<String> candidates) {
    if (candidates == null) return;
    for (String word : candidates) {
      if (result.size() >= 3) return;
      boolean seen = false;
      for (String existing : result) seen |= existing.equalsIgnoreCase(word);
      if (!seen) result.add(word);
    }
  }

  private static String capitalize(String word) {
    if (word.isEmpty() || Character.isUpperCase(word.codePointAt(0))) return word;
    int first = word.offsetByCodePoints(0, 1);
    return word.substring(0, first).toUpperCase(Locale.ROOT) + word.substring(first);
  }

  private static Map<String, Map<String, List<String>>> data() {
    if (parsed != null) return parsed;
    Map<String, Map<String, List<String>>> all = new HashMap<>();
    for (String line : DATA) {
      String[] fields = line.split("\\t", -1);
      Map<String, List<String>> words = new HashMap<>();
      words.put("", List.of(fields[1].split(",")));
      for (String entry : fields[2].split(";")) {
        int equals = entry.indexOf('=');
        words.put(entry.substring(0, equals), List.of(entry.substring(equals + 1).split(",")));
      }
      all.put(fields[0], words);
    }
    parsed = all;
    return parsed;
  }
}
'''

write_new(JAVA / "NextWords.java", NEXT_WORDS_JAVA)
write_new(
    ROOT / "ui-demo/app/src/test/java/hu/keyboard/proof/NextWordsTest.java",
    '''// SPDX-License-Identifier: GPL-3.0-only
package hu.keyboard.proof;

import static org.junit.Assert.*;

import java.util.List;
import org.junit.Test;

public final class NextWordsTest {
  @Test
  public void sentenceStartersAreCapitalized() {
    assertEquals(List.of("Hola", "Vale", "Gracias"), NextWords.suggest("es", "", true));
    assertEquals(List.of("hola", "vale", "gracias"), NextWords.suggest("es", "", false));
  }

  @Test
  public void frequentPairsChain() {
    assertEquals(List.of("qué", "buenas", "perdona"), NextWords.suggest("es", "Hola", false));
    assertEquals("tal", NextWords.suggest("es", "qué", false).get(0));
    assertEquals("favor", NextWords.suggest("es", "por", false).get(0));
  }

  @Test
  public void spaceAfterAWordOffersTheNextOnes() {
    // Regression: trimming the space first made "Hola " look mid-word, so the
    // strip emptied exactly when the proposals should chain.
    assertEquals("Hola", NextWords.context("Hola "));
    assertEquals("Hola", NextWords.context("Hola  "));
    assertEquals("Hola", NextWords.context("Hola, "));
    assertEquals(
        List.of("qué", "buenas", "perdona"),
        NextWords.suggest("es", NextWords.context("Hola "), false));
    assertNull(NextWords.context("Hola"));
    assertNull(NextWords.context("en 2027 "));
    assertEquals("", NextWords.context(""));
    assertEquals("", NextWords.context("Hola. "));
    assertEquals("", NextWords.context("Hola.\\n"));
  }

  @Test
  public void unknownWordsFallBackToConnectors() {
    assertEquals(List.of("que", "de", "y"), NextWords.suggest("es", "ordenador", false));
  }

  @Test
  public void everyLanguageOffersThree() {
    for (String language : List.of("en", "hu", "de", "fr", "es", "it", "pt", "pl", "nl")) {
      assertEquals(3, NextWords.suggest(language, "", true).size());
      assertEquals(3, NextWords.suggest(language, "gracias", false).size());
    }
  }
}
''',
)

# View: next words share the strip, below dictation, paste and completions.
edit(
    view,
    """    /** A suggestion strip slot was tapped; null pastes the offered clipboard text. */
    default void pick(String value) {}""",
    """    /** A suggestion strip slot was tapped; null pastes the offered clipboard text. */
    default void pick(String value) {}

    /** A next-word proposal was tapped; insert it with its space. */
    default void pickNextWord(String value) {}""",
)
edit(
    view,
    "  // True while the window blurs what is behind it; the tint then can be lighter (frosted glass).\n",
    """  // Fork change 3: next-word proposals for when no word is in progress.
  private String[] nextWords = new String[3];
  // Own latch (the author's stripLatched is only on main, not in the latest
  // release tag): proposals shown once keep the strip's room while typing.
  private boolean nextStripLatched;

  public void showNextWords(List<String> values) {
    nextWords = new String[3];
    if (values != null)
      for (int i = 0; i < Math.min(3, values.size()); i++) nextWords[i] = values.get(i);
    if (stripShown && hasNextWords()) nextStripLatched = true;
    invalidate();
  }

  private boolean hasNextWords() {
    if (passwordEditor || emojiSearch) return false;
    for (String word : nextWords) if (word != null) return true;
    return false;
  }

  /** Next words show only while nothing else owns the strip. */
  private boolean nextWordMode() {
    return dictation == null
        && clipPreview == null
        && suggestions.typed().isEmpty()
        && hasNextWords();
  }
  // True while the window blurs what is behind it; the tint then can be lighter (frosted glass).
""",
    marker="private String[] nextWords",
)
# stripHeldOnly() exists only on the author's main (after the v0.8.4-preview
# tag the workflow builds); where it exists, held room must not count while
# next-word proposals are the strip's content.
if "stripHeldOnly" in view.read_text(encoding="utf-8"):
    edit(
        view,
        "    return stripLatched && suggestions.typed().isEmpty() && clipPreview == null;",
        "    return stripLatched && suggestions.typed().isEmpty() && clipPreview == null && !nextWordMode();",
    )
edit(
    view,
    """  public boolean stripVisible() {
    if (!imeMode || privateEditor) return false;""",
    """  public boolean stripVisible() {
    if (!imeMode) return false;
    // Next words are generic lists, so no-personalized-learning fields keep them,
    // and keep the strip's room while typing so the keyboard does not jump.
    if (nextWordMode()) return stripShown;
    if (privateEditor) return stripShown && nextStripLatched && !passwordEditor && !emojiSearch;""",
)
edit(
    view,
    """    suggestions = CompositionSession.Suggestions.NONE;
    enterLabel = action;""",
    """    suggestions = CompositionSession.Suggestions.NONE;
    nextWords = new String[3];
    emojiSuggestion = null;
    nextStripLatched = false;
    enterLabel = action;""",
)
edit(
    view,
    "    if (privateEditor) return new String[3];",
    "    if (privateEditor && !nextWordMode()) return new String[3];",
)
edit(
    view,
    """    if (suggestions.typed().isEmpty())
      return new String[] {null, clipPreview, null};""",
    """    if (nextWordMode()) return nextWords.clone();
    if (suggestions.typed().isEmpty())
      return new String[] {null, clipPreview, null};""",
)
edit(
    view,
    "    boolean idleClip = (dictation != null || suggestions.typed().isEmpty()) && slots[1] != null;",
    "    boolean idleClip =\n"
    "        (dictation != null || (suggestions.typed().isEmpty() && clipPreview != null))\n"
    "            && slots[1] != null;",
)
edit(
    view,
    """    String[] slots = stripSlots();
    if (dictation != null || suggestions.typed().isEmpty()) return slots[1] == null ? -1 : 1;""",
    """    String[] slots = stripSlots();
    if (dictation != null || (suggestions.typed().isEmpty() && !nextWordMode()))
      return slots[1] == null ? -1 : 1;""",
)
edit(
    view,
    """    if (suggestions.typed().isEmpty()) {
      output.pick(null);
      return;
    }""",
    """    if (nextWordMode()) {
      String value = stripSlots()[i];
      if (value != null && value.equals(emojiSuggestion)) output.pickEmoji(value);
      else if (value != null) output.pickNextWord(value);
      return;
    }
    if (suggestions.typed().isEmpty()) {
      output.pick(null);
      return;
    }""",
)

# Service: compute proposals from the text before the cursor, never storing it.
edit(
    service,
    """                applyWindowTheme();
                if (composition != null) {""",
    """                if ("next_word".equals(k) || "language".equals(k)) refreshStrip();
                applyWindowTheme();
                if (composition != null) {""",
    marker='"next_word".equals(k)',
)
# Two shapes: the author's main has the strip latch/idle release (added after
# the v0.8.4-preview tag), the tag the workflow builds does not.
edit_any(
    service,
    [
        (
            """  private void refreshStrip() {
    if (keyboard == null) return;
    String preview = updatePasteDisplay();
    boolean privateField = !inputViewActive || searching || privateEditor(getCurrentInputEditorInfo());
    keyboard.showSuggestions(privateField ? CompositionSession.Suggestions.NONE : shown, preview);
    stripHandler.removeCallbacks(releaseStrip);
    if (privateField || !stripEnabled()) keyboard.releaseStripRoom();""",
            """  private void refreshStrip() {
    if (keyboard == null) return;
    String preview = updatePasteDisplay();
    boolean privateField = !inputViewActive || searching || privateEditor(getCurrentInputEditorInfo());
    // A paste offer owns the strip; next words only fill it when it is free.
    List<String> next = preview == null ? nextWordSuggestions() : List.of();
    String emoji = preview == null ? emojiSuggestion() : null;
    if (emoji != null && shown.typed().isEmpty()) next = withEmojiSlot(next, emoji);
    keyboard.showSuggestions(privateField ? CompositionSession.Suggestions.NONE : shown, preview);
    keyboard.showEmojiSuggestion(emoji);
    keyboard.showNextWords(next);
    stripHandler.removeCallbacks(releaseStrip);
    if (!next.isEmpty()) {
      // Proposals are content, not held room: keep the strip while they show.
    } else if (!inputViewActive
        || searching
        || sensitive
        || !stripEnabled()
        || (privateField && !settings.enabled("next_word", true)))
      keyboard.releaseStripRoom();""",
        ),
        (
            """  private void refreshStrip() {
    if (keyboard == null) return;
    String preview = updatePasteDisplay();
    boolean privateField = !inputViewActive || searching || privateEditor(getCurrentInputEditorInfo());
    keyboard.showSuggestions(privateField ? CompositionSession.Suggestions.NONE : shown, preview);
    applyHeight();
  }""",
            """  private void refreshStrip() {
    if (keyboard == null) return;
    String preview = updatePasteDisplay();
    boolean privateField = !inputViewActive || searching || privateEditor(getCurrentInputEditorInfo());
    // A paste offer owns the strip; next words only fill it when it is free.
    List<String> next = preview == null ? nextWordSuggestions() : List.of();
    String emoji = preview == null ? emojiSuggestion() : null;
    if (emoji != null && shown.typed().isEmpty()) next = withEmojiSlot(next, emoji);
    keyboard.showSuggestions(privateField ? CompositionSession.Suggestions.NONE : shown, preview);
    keyboard.showEmojiSuggestion(emoji);
    keyboard.showNextWords(next);
    applyHeight();
  }""",
        ),
    ],
    marker="noteOfferedNextWords(next, emoji)",
)
edit(
    service,
    """      keyboard.showSuggestions(CompositionSession.Suggestions.NONE, null);""",
    """      keyboard.showSuggestions(CompositionSession.Suggestions.NONE, null);
      keyboard.showEmojiSuggestion(null);
      keyboard.showNextWords(List.of());""",
)
edit(
    service,
    "  @Override\n  public void pick(String value) {",
    '''  /**
   * Fork change 3: three likely next words when no word is in progress, from
   * fixed lists for the typing language. Passwords and emoji search get none;
   * no-personalized-learning fields (Muse) keep them because the lists are
   * generic and nothing typed is learned or stored. While a word is being
   * typed, completion/correction suggestions own the strip instead.
   */
  private List<String> nextWordSuggestions() {
    EditorInfo info = getCurrentInputEditorInfo();
    if (!inputViewActive
        || searching
        || sensitive
        || info == null
        || !stripEnabled()
        || !settings.enabled("next_word", true)
        || !shown.typed().isEmpty()) return List.of();
    if ((info.inputType & InputType.TYPE_MASK_CLASS) != InputType.TYPE_CLASS_TEXT
        || (info.inputType & InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS) != 0) return List.of();
    int variation = info.inputType & InputType.TYPE_MASK_VARIATION;
    if (variation == InputType.TYPE_TEXT_VARIATION_EMAIL_ADDRESS
        || variation == InputType.TYPE_TEXT_VARIATION_WEB_EMAIL_ADDRESS
        || variation == InputType.TYPE_TEXT_VARIATION_URI) return List.of();
    InputConnection ic = getCurrentInputConnection();
    if (ic == null) return List.of();
    CharSequence selected = ic.getSelectedText(0);
    if (selected != null && selected.length() > 0) return List.of();
    CharSequence after = ic.getTextAfterCursor(1, 0);
    if (after != null && after.length() > 0 && Character.isLetterOrDigit(after.charAt(0)))
      return List.of();
    CharSequence beforeText = ic.getTextBeforeCursor(128, 0);
    if (beforeText == null)
      return NextWords.suggest(settings.language(), "", capitalsAtCursor());
    // Null context is mid-word or after a number: completions own the strip.
    // A trailing space finishes the word, so "Hola " proposes what follows.
    String previous = NextWords.context(beforeText.toString());
    if (previous == null) return List.of();
    return NextWords.suggest(
        settings.language(), previous, previous.isEmpty() && capitalsAtCursor());
  }

  @Override
  public void pickNextWord(String value) {
    endDictation();
    if (searching || sensitive || value == null || value.isEmpty()) return;
    InputConnection ic = getCurrentInputConnection();
    if (ic == null) return;
    composition.finish();
    CharSequence before = ic.getTextBeforeCursor(1, 0);
    String prefix = "";
    if (before != null && before.length() > 0) {
      char last = before.charAt(before.length() - 1);
      if (!Character.isWhitespace(last) && last != '¿' && last != '¡' && last != '('
          && last != '«' && last != '"') prefix = " ";
    }
    ic.commitText(prefix + value + " ", 1);
    updateShift();
    refreshStrip();
  }

  @Override
  public void pick(String value) {''',
    marker="private List<String> nextWordSuggestions()",
)

# Setting, next to the delete slider in correction and suggestions, on by default.
edit(
    settings,
    """    toggle(getString(R.string.delete_slider), "delete_slider", true);
    note(
        getString(R.string.delete_slider_note));""",
    """    toggle(getString(R.string.delete_slider), "delete_slider", true);
    note(
        getString(R.string.delete_slider_note));
    toggle(getString(R.string.next_word), "next_word", true);
    note(
        getString(R.string.next_word_note));""",
)

NEXT_WORD_LOCALES = {
    "values": {
        "next_word": "Next-word suggestions",
        "next_word_note": "When no word is being typed, the strip offers likely next words from fixed lists for the typing language. With learning on, suggestions learned on this phone come first.",
    },
    "values-es": {
        "next_word": "Sugerencias de palabra siguiente",
        "next_word_note": "Sin palabra en curso, la franja ofrece palabras siguientes probables de listas fijas del idioma. Con el aprendizaje encendido, primero van las sugerencias aprendidas en este móvil.",
    },
    "values-hu": {
        "next_word": "Következő szó javaslatai",
        "next_word_note": "Ha nem írsz éppen szót, a sáv a nyelv rögzített listáiból ajánl valószínű következő szavakat. Bekapcsolt tanulás mellett az ezen a telefonon tanult javaslatok jönnek először.",
    },
    "values-de": {
        "next_word": "Vorschläge für das nächste Wort",
        "next_word_note": "Ohne laufendes Wort bietet die Leiste wahrscheinliche nächste Wörter aus festen Listen der Sprache. Mit eingeschaltetem Lernen kommen die auf diesem Telefon gelernten Vorschläge zuerst.",
    },
    "values-fr": {
        "next_word": "Suggestions du mot suivant",
        "next_word_note": "Sans mot en cours, la barre propose des mots suivants probables issus de listes fixes de la langue. Avec l’apprentissage activé, les suggestions apprises sur ce téléphone passent d’abord.",
    },
    "values-it": {
        "next_word": "Suggerimenti per la parola successiva",
        "next_word_note": "Senza una parola in corso, la barra propone parole successive probabili da liste fisse della lingua. Con l’apprendimento attivo, i suggerimenti imparati su questo telefono vengono prima.",
    },
    "values-pt-rBR": {
        "next_word": "Sugestões da próxima palavra",
        "next_word_note": "Sem uma palavra em curso, a barra oferece próximas palavras prováveis de listas fixas do idioma. Com a aprendizagem ligada, as sugestões aprendidas neste telemóvel vêm primeiro.",
    },
    "values-pl": {
        "next_word": "Podpowiedzi następnego słowa",
        "next_word_note": "Gdy nie wpisujesz słowa, pasek proponuje prawdopodobne następne słowa ze stałych list języka. Przy włączonym uczeniu podpowiedzi nauczone na tym telefonie są pierwsze.",
    },
    "values-nl": {
        "next_word": "Suggesties voor het volgende woord",
        "next_word_note": "Zonder lopend woord biedt de balk waarschijnlijke volgende woorden uit vaste lijsten van de taal. Met leren aan komen de op deze telefoon geleerde suggesties eerst.",
    },
}

for folder, values in NEXT_WORD_LOCALES.items():
    path = MAIN / "res" / folder / "strings.xml"
    text = path.read_text(encoding="utf-8")
    additions = "".join(
        f'    <string name="{key}">"{values[key]}"</string>\n'
        for key in ("next_word", "next_word_note")
        if f'name="{key}"' not in text
    )
    if additions:
        if "</resources>" not in text:
            raise SystemExit(f"PATCH ANCHOR MISSING in {folder}/strings.xml: </resources>")
        path.write_text(text.replace("</resources>", additions + "</resources>", 1), encoding="utf-8")
        changed.append(str(path.relative_to(ROOT)))

# ---------------------------------------------------------------- change 4: learning
# Optional on-device learning for next-word suggestions, on by default at the
# owner's request: counts of word pairs per typing language, kept only in this
# phone's private app storage, never sent or synced (each phone learns its
# own; a new phone starts from zero, and app backup is disabled upstream).
# Hard privacy gates: never learns or shows learned words in password,
# private or no-personalized-learning fields (Muse), email, URL, numeric,
# name/address or emoji-search fields. Only plain letter words are counted,
# with a size cap and pruning of the least used pairs. Turning the setting
# off stops learning and stops using what was learned, without deleting it;
# a separate row deletes it. If next-word suggestions are off, no learning.

LEARNED_WORDS_JAVA = r'''// SPDX-License-Identifier: GPL-3.0-only
package hu.keyboard.proof;

import android.text.InputType;
import android.view.inputmethod.EditorInfo;
import java.text.Normalizer;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.HashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;

/**
 * Fork changes 4 and 8: on-device learning for suggestions. Counts word pairs,
 * two-word contexts and repeated personal words per typing language, with
 * recent use, tapped proposals and repeatedly ignored proposals weighing into
 * the ranking. The counts live only in this phone's private app storage:
 * nothing is sent anywhere or synced, so each phone learns its own and a new
 * phone starts from zero. The service decides which fields may teach or show
 * learned words; this class also carries that field decision so it can be
 * tested, validates plain letter words and keeps every store bounded.
 */
final class LearnedWords {
  static final int MAX_PAIRS = 3000;
  static final int MAX_TRIGRAMS = 3000;
  static final int MAX_WORDS = 1500;
  private static final int PRUNE_PAIRS_TO = 2400;
  private static final int PRUNE_TRIGRAMS_TO = 2400;
  private static final int PRUNE_WORDS_TO = 1200;
  private static final int MAX_PER_PAIR_CONTEXT = 20;
  private static final int MAX_PER_TRIGRAM_CONTEXT = 12;
  private static final int MAX_COUNT = 999;
  private static final int MAX_TAPS = 99;
  private static final int MAX_IGNORES = 99;
  private static final int MAX_WORD = 24;
  private static final double HALF_LIFE_DAYS = 45.0;
  private static final double STRONG_SCORE = 1.15;

  private static final class Entry {
    int count;
    int lastDay;
    int taps;
    int ignores;
    String display;
  }

  private static final class Scored {
    final String word;
    final double score;
    final int ignores;

    Scored(String word, double score, int ignores) {
      this.word = word;
      this.score = score;
      this.ignores = ignores;
    }
  }

  // Pair key: language + '\t' + previous ("" = sentence start) + '\t' + next.
  // Trigram key: language + '\t' + previousTwo + '\t' + previous + '\t' + next.
  // Word key: language + '\t' + word.
  private final Map<String, Entry> pairs = new HashMap<>();
  private final Map<String, Entry> trigrams = new HashMap<>();
  private final Map<String, Entry> words = new HashMap<>();

  int size() {
    return pairs.size() + trigrams.size() + words.size();
  }

  void clear() {
    pairs.clear();
    trigrams.clear();
    words.clear();
  }

  /**
   * Hard field gate for learning and learned words: ordinary text only.
   * Passwords, private or no-personalized-learning fields (Muse), email, URL,
   * numeric, name/address and no-suggestions fields are all out.
   */
  static boolean allowedField(int inputType, int imeOptions) {
    if ((imeOptions & EditorInfo.IME_FLAG_NO_PERSONALIZED_LEARNING) != 0) return false;
    if ((inputType & InputType.TYPE_MASK_CLASS) != InputType.TYPE_CLASS_TEXT
        || (inputType & InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS) != 0) return false;
    int variation = inputType & InputType.TYPE_MASK_VARIATION;
    return variation != InputType.TYPE_TEXT_VARIATION_PASSWORD
        && variation != InputType.TYPE_TEXT_VARIATION_VISIBLE_PASSWORD
        && variation != InputType.TYPE_TEXT_VARIATION_WEB_PASSWORD
        && variation != InputType.TYPE_TEXT_VARIATION_EMAIL_ADDRESS
        && variation != InputType.TYPE_TEXT_VARIATION_WEB_EMAIL_ADDRESS
        && variation != InputType.TYPE_TEXT_VARIATION_URI
        && variation != InputType.TYPE_TEXT_VARIATION_PERSON_NAME
        && variation != InputType.TYPE_TEXT_VARIATION_POSTAL_ADDRESS;
  }

  /**
   * Counts one finished word with its two-word context. {@code previousTwo}
   * null means the word before {@code previous} is unknown, so only the pair
   * is counted; {@code previous} null means only the personal word is counted.
   * Empty strings mark a sentence start. Returns true when the store changed.
   */
  boolean learnContext(
      String language, String previousTwo, String previous, String next, int day) {
    String word = normalize(next);
    if (language == null || language.isEmpty() || word == null) return false;
    boolean changed = learnWord(language, word, displayCandidate(next, previous), day);
    if (previous == null) return changed;
    String before = normalizeOrEmpty(previous);
    if (before == null) return changed;
    String pairPrefix = language + "\t" + before + "\t";
    changed |= increment(pairs, pairPrefix + word, day, pairPrefix, MAX_PER_PAIR_CONTEXT);
    if (previousTwo != null) {
      String beforeTwo = normalizeOrEmpty(previousTwo);
      if (beforeTwo != null) {
        String trigramPrefix = language + "\t" + beforeTwo + "\t" + before + "\t";
        changed |=
            increment(
                trigrams, trigramPrefix + word, day, trigramPrefix, MAX_PER_TRIGRAM_CONTEXT);
      }
    }
    pruneAll();
    return changed;
  }

  /** Counts the words of a dictated text, capped, skipping code-like tokens. */
  boolean learnText(String language, String text, int day) {
    if (text == null) return false;
    boolean changed = false;
    String previousTwo = "";
    String previous = "";
    int learned = 0;
    int i = 0;
    while (i < text.length() && learned < 60) {
      int cp = text.codePointAt(i);
      if (Character.isLetter(cp)) {
        int start = i;
        while (i < text.length()) {
          int c = text.codePointAt(i);
          if (!Character.isLetter(c) && c != '\'' && c != '’' && c != '-') break;
          i += Character.charCount(c);
        }
        boolean glued =
            (start > 0 && isCodeGlue(text.charAt(start - 1)))
                || (i < text.length() && isCodeGlue(text.charAt(i)));
        String raw = text.substring(start, i);
        if (glued || normalize(raw) == null) {
          previousTwo = null;
          previous = null;
          continue;
        }
        changed |= learnContext(language, previousTwo, previous, raw, day);
        previousTwo = previous;
        previous = normalize(raw);
        learned++;
      } else {
        if (isSentenceEnd((char) cp)) {
          previousTwo = "";
          previous = "";
        }
        i += Character.charCount(cp);
      }
    }
    return changed;
  }

  /**
   * Three proposals. Strong two-word contexts first, then strong pairs, then
   * the fixed list (with repeatedly ignored words pushed to its end), then
   * weaker learned words fill any gap, so one typo does not jump ahead.
   */
  List<String> suggest(
      String language,
      String previousTwo,
      String previous,
      boolean capitalize,
      List<String> fixed,
      int day) {
    String before = previous == null ? null : normalizeOrEmpty(previous);
    String beforeTwo = previousTwo == null ? null : normalizeOrEmpty(previousTwo);
    List<Scored> strongTrigrams = new ArrayList<>();
    List<Scored> weakTrigrams = new ArrayList<>();
    List<Scored> strongPairs = new ArrayList<>();
    List<Scored> weakPairs = new ArrayList<>();
    Map<String, Scored> learnedByWord = new HashMap<>();
    if (language != null && before != null) {
      if (beforeTwo != null)
        collect(
            trigrams,
            language + "\t" + beforeTwo + "\t" + before + "\t",
            true,
            day,
            strongTrigrams,
            weakTrigrams,
            learnedByWord);
      collect(
          pairs,
          language + "\t" + before + "\t",
          false,
          day,
          strongPairs,
          weakPairs,
          learnedByWord);
    }
    Comparator<Scored> byScore =
        Comparator.<Scored>comparingDouble(s -> s.score).reversed().thenComparing(s -> s.word);
    strongTrigrams.sort(byScore);
    weakTrigrams.sort(byScore);
    strongPairs.sort(byScore);
    weakPairs.sort(byScore);

    List<String> result = new ArrayList<>();
    for (Scored scored : strongTrigrams) add(result, scored.word, capitalize);
    for (Scored scored : strongPairs) add(result, scored.word, capitalize);
    if (fixed != null) {
      List<String> demoted = new ArrayList<>();
      for (String word : fixed) {
        Scored learned = learnedByWord.get(normalize(word));
        if (learned != null && learned.ignores >= 3 && learned.score < STRONG_SCORE)
          demoted.add(word);
        else add(result, word, false);
      }
      for (String word : demoted) add(result, word, false);
    }
    for (Scored scored : weakTrigrams) add(result, scored.word, capitalize);
    for (Scored scored : weakPairs) add(result, scored.word, capitalize);
    return result;
  }

  private static void collect(
      Map<String, Entry> map,
      String prefix,
      boolean trigram,
      int day,
      List<Scored> strong,
      List<Scored> weak,
      Map<String, Scored> byWord) {
    for (Map.Entry<String, Entry> entry : map.entrySet()) {
      if (!entry.getKey().startsWith(prefix)) continue;
      String word = entry.getKey().substring(prefix.length());
      double score = score(entry.getValue(), day) * (trigram ? 1.35 : 1.0);
      Scored scored = new Scored(word, score, entry.getValue().ignores);
      if (entry.getValue().count >= 2 && score >= STRONG_SCORE) strong.add(scored);
      else weak.add(scored);
      Scored old = byWord.get(word);
      if (old == null || score > old.score) byWord.put(word, scored);
    }
  }

  /**
   * Personal completions for the word being typed: repeated words and names
   * from this phone only, accent-insensitive, best first. Never an
   * autocorrection; the service only offers them in the strip.
   */
  List<String> completions(String language, String typed, int day) {
    String prefix = normalize(typed);
    if (language == null || prefix == null || prefix.codePointCount(0, prefix.length()) < 2)
      return List.of();
    String foldedPrefix = fold(prefix);
    List<Scored> matches = new ArrayList<>();
    Map<String, String> displays = new HashMap<>();
    String languagePrefix = language + "\t";
    for (Map.Entry<String, Entry> entry : words.entrySet()) {
      if (!entry.getKey().startsWith(languagePrefix)) continue;
      Entry value = entry.getValue();
      if (value.count < 3 && !(value.count >= 2 && value.taps > 0)) continue;
      String word = entry.getKey().substring(languagePrefix.length());
      if (word.equals(prefix) || !fold(word).startsWith(foldedPrefix)) continue;
      String display = value.display == null ? word : value.display;
      displays.put(word, matchCase(typed, display));
      matches.add(new Scored(word, score(value, day), value.ignores));
    }
    matches.sort(
        Comparator.<Scored>comparingDouble(s -> s.score).reversed().thenComparing(s -> s.word));
    List<String> result = new ArrayList<>();
    for (Scored scored : matches) {
      if (result.size() >= 3) break;
      result.add(displays.get(scored.word));
    }
    return result;
  }

  /** A tapped next-word proposal: it rises, and its ignores are forgiven. */
  boolean tap(String language, String previousTwo, String previous, String word, int day) {
    String next = normalize(word);
    if (language == null || next == null || previous == null) return false;
    String before = normalizeOrEmpty(previous);
    if (before == null) return false;
    boolean changed = tapEntry(pairs.get(language + "\t" + before + "\t" + next), day);
    if (previousTwo != null) {
      String beforeTwo = normalizeOrEmpty(previousTwo);
      if (beforeTwo != null)
        changed |=
            tapEntry(trigrams.get(language + "\t" + beforeTwo + "\t" + before + "\t" + next), day);
    }
    changed |= tapWord(language, next, day);
    return changed;
  }

  /** A tapped completion of a personal word. */
  boolean tapWord(String language, String word, int day) {
    String next = normalize(word);
    if (language == null || next == null) return false;
    return tapEntry(words.get(language + "\t" + next), day);
  }

  private static boolean tapEntry(Entry entry, int day) {
    if (entry == null) return false;
    boolean changed = false;
    if (entry.taps < MAX_TAPS) {
      entry.taps++;
      changed = true;
    }
    if (entry.ignores > 0) {
      entry.ignores = 0;
      changed = true;
    }
    if (day > entry.lastDay) {
      entry.lastDay = day;
      changed = true;
    }
    return changed;
  }

  /**
   * A shown proposal the user passed over by finishing a different word. Only
   * learned entries are lowered, gradually: one pass changes little, repeated
   * passes push the word behind the fixed list without deleting it.
   */
  boolean ignore(String language, String previousTwo, String previous, String word, int day) {
    String next = normalize(word);
    if (language == null || next == null || previous == null) return false;
    String before = normalizeOrEmpty(previous);
    if (before == null) return false;
    boolean changed = ignoreEntry(pairs.get(language + "\t" + before + "\t" + next), day);
    if (previousTwo != null) {
      String beforeTwo = normalizeOrEmpty(previousTwo);
      if (beforeTwo != null)
        changed |=
            ignoreEntry(
                trigrams.get(language + "\t" + beforeTwo + "\t" + before + "\t" + next), day);
    }
    return changed;
  }

  private static boolean ignoreEntry(Entry entry, int day) {
    if (entry == null || entry.count == 0) return false;
    boolean changed = false;
    if (entry.ignores < MAX_IGNORES) {
      entry.ignores++;
      changed = true;
    }
    if (day > entry.lastDay) {
      entry.lastDay = day;
      changed = true;
    }
    return changed;
  }

  private static double score(Entry entry, int day) {
    double recency;
    if (entry.lastDay <= 0) recency = 0.7; // Migrated counts: neither fresh nor ancient.
    else {
      int age = Math.max(0, day - entry.lastDay);
      recency = Math.max(0.2, Math.pow(0.5, age / HALF_LIFE_DAYS));
    }
    double taps = 1.0 + Math.min(entry.taps, 8) * 0.6;
    double ignores = 1.0 + Math.min(entry.ignores, 16) * 0.22;
    return entry.count * recency * taps / ignores;
  }

  private boolean learnWord(String language, String word, String display, int day) {
    String key = language + "\t" + word;
    Entry entry = words.get(key);
    boolean changed = false;
    if (entry == null) {
      entry = new Entry();
      entry.display = display;
      words.put(key, entry);
      changed = true;
    }
    if (entry.count < MAX_COUNT) {
      entry.count++;
      changed = true;
    }
    if (entry.ignores > 0) {
      entry.ignores = Math.max(0, entry.ignores - 2);
      changed = true;
    }
    if (day > entry.lastDay) {
      entry.lastDay = day;
      changed = true;
    }
    if (display != null && !display.equals(word) && !display.equals(entry.display)) {
      entry.display = display;
      changed = true;
    } else if (entry.display == null) {
      entry.display = word;
      changed = true;
    }
    pruneAll();
    return changed;
  }

  /** Keeps a name's capitals ("Jonás" mid-sentence), not sentence-start case. */
  private static String displayCandidate(String raw, String previous) {
    String word = normalize(raw);
    if (word == null || raw == null) return word;
    String value = raw.strip();
    while (!value.isEmpty() && "'’-".indexOf(value.charAt(0)) >= 0) value = value.substring(1);
    while (!value.isEmpty() && "'’-".indexOf(value.charAt(value.length() - 1)) >= 0)
      value = value.substring(0, value.length() - 1);
    if (!word.equals(normalize(value))) return word;
    boolean upperFirst = Character.isUpperCase(value.codePointAt(0));
    boolean upperLater =
        value.codePoints().skip(1).anyMatch(Character::isUpperCase);
    if (!upperFirst && !upperLater) return word;
    if (previous == null || previous.isEmpty()) return upperLater ? value : word;
    if (value.equals(value.toUpperCase(Locale.ROOT)) && value.length() > 1)
      return capitalize(word);
    return value;
  }

  private static boolean increment(
      Map<String, Entry> map, String key, int day, String prefix, int maxPerContext) {
    Entry entry = map.get(key);
    boolean changed = false;
    if (entry == null) {
      pruneContext(map, prefix, maxPerContext);
      entry = new Entry();
      map.put(key, entry);
      changed = true;
    }
    if (entry.count < MAX_COUNT) {
      entry.count++;
      changed = true;
    }
    if (entry.ignores > 0) {
      entry.ignores = Math.max(0, entry.ignores - 2);
      changed = true;
    }
    if (day > entry.lastDay) {
      entry.lastDay = day;
      changed = true;
    }
    return changed;
  }

  private static void add(List<String> result, String word, boolean capitalize) {
    if (result.size() >= 3 || word == null) return;
    for (String existing : result) if (existing.equalsIgnoreCase(word)) return;
    result.add(capitalize ? capitalize(word) : word);
  }

  private static String capitalize(String word) {
    if (word.isEmpty() || Character.isUpperCase(word.codePointAt(0))) return word;
    int first = word.offsetByCodePoints(0, 1);
    return word.substring(0, first).toUpperCase(Locale.ROOT) + word.substring(first);
  }

  private static String matchCase(String typed, String display) {
    if (typed == null || typed.isEmpty() || display == null || display.isEmpty()) return display;
    if (typed.length() > 1 && typed.equals(typed.toUpperCase(Locale.ROOT)))
      return display.toUpperCase(Locale.ROOT);
    return Character.isUpperCase(typed.codePointAt(0)) ? capitalize(display) : display;
  }

  private static String fold(String word) {
    return Normalizer.normalize(word, Normalizer.Form.NFD).replaceAll("\\p{M}+", "");
  }

  /** Plain letter words only: no digits, codes, addresses or long tokens. */
  static String normalize(String word) {
    if (word == null) return null;
    String value = word.strip().toLowerCase(Locale.ROOT);
    while (!value.isEmpty() && "'’-".indexOf(value.charAt(0)) >= 0) value = value.substring(1);
    while (!value.isEmpty() && "'’-".indexOf(value.charAt(value.length() - 1)) >= 0)
      value = value.substring(0, value.length() - 1);
    int length = value.codePointCount(0, value.length());
    if (length < 1 || length > MAX_WORD) return null;
    boolean letter = false;
    for (int i = 0; i < value.length(); ) {
      int cp = value.codePointAt(i);
      if (Character.isLetter(cp)) letter = true;
      else if (cp != '\'' && cp != '’' && cp != '-') return null;
      i += Character.charCount(cp);
    }
    return letter ? value : null;
  }

  private static String normalizeOrEmpty(String word) {
    return word == null || word.isEmpty() ? "" : normalize(word);
  }

  /**
   * The two finished words before the cursor as {previousTwo, previous}, for
   * proposals: {"", ""} at a sentence start, previousTwo null when the word
   * before previous is unknown, or null mid-word, after a number or in
   * code-like text, where learned words must not show.
   */
  static String[] contextWords(String before) {
    if (before == null || before.isEmpty()) return new String[] {"", ""};
    int end = before.length();
    boolean separated = false;
    while (end > 0) {
      char c = before.charAt(end - 1);
      if (c == '\n') return new String[] {"", ""};
      if (c != ' ' && c != '\t') break;
      separated = true;
      end--;
    }
    if (end == 0) return new String[] {"", ""};
    char last = before.charAt(end - 1);
    if (Character.isDigit(last)) return null;
    if (isSentenceEnd(last) || isOpening(last)) return new String[] {"", ""};
    if (Character.isLetter(last) && !separated) return null;
    if (last == '-' || last == '\'' || last == '’') return null;
    while (end > 0 && ",;:)]}\u00bb\"".indexOf(before.charAt(end - 1)) >= 0) end--;
    if (end == 0) return new String[] {"", ""};
    if (!Character.isLetter(before.charAt(end - 1))) return null;
    int start = wordStart(before, end);
    if (start >= end || gluedToCode(before, start)) return null;
    String previous = normalize(before.substring(start, end));
    if (previous == null) return null;
    return new String[] {scanBeforeWord(before, start), previous};
  }

  /**
   * The last finished triple in the text before the cursor as
   * {previousTwo, previous, next}, with empty strings at a sentence start,
   * previousTwo or previous null when unknown, next in its typed case, or
   * null when there is no clean word (mid-code, address-like text, or a
   * separator that was already counted).
   */
  static String[] lastWords(String before) {
    if (before == null || before.isEmpty()) return null;
    int end = before.length();
    int spaces = 0;
    while (end > 0 && (before.charAt(end - 1) == ' ' || before.charAt(end - 1) == '\t')) {
      end--;
      spaces++;
    }
    if (end == 0 || spaces > 1) return null;
    char last = before.charAt(end - 1);
    if (isBoundary(last)) {
      if (spaces > 0) return null; // "word. " was already counted at the period
      end--;
      while (end > 0 && (before.charAt(end - 1) == ' ' || before.charAt(end - 1) == '\t')) end--;
      if (end == 0) return null;
      last = before.charAt(end - 1);
    }
    if (!Character.isLetter(last)) return null;
    int nextStart = wordStart(before, end);
    if (nextStart >= end || gluedToCode(before, nextStart)) return null;
    String next = before.substring(nextStart, end);
    if (normalize(next) == null) return null;
    String[] context = previousContext(before, nextStart);
    if (context == null) return null;
    return new String[] {context[0], context[1], next};
  }

  /** The last finished pair as {previous, next}, or null; see lastWords. */
  static String[] lastPair(String before) {
    String[] words = lastWords(before);
    if (words == null || words[1] == null) return null;
    return new String[] {words[1], normalize(words[2])};
  }

  /** Context before a finished word: {previousTwo, previous}, or null if code-like. */
  private static String[] previousContext(String text, int wordStart) {
    int i = wordStart;
    while (i > 0 && (text.charAt(i - 1) == ' ' || text.charAt(i - 1) == '\t')) i--;
    if (i == 0) return new String[] {"", ""};
    char c = text.charAt(i - 1);
    if (isSentenceEnd(c) || isOpening(c)) return new String[] {"", ""};
    if (c == ',' || c == ';' || c == ':') {
      i--;
      while (i > 0 && (text.charAt(i - 1) == ' ' || text.charAt(i - 1) == '\t')) i--;
      if (i == 0) return new String[] {"", ""};
      c = text.charAt(i - 1);
      if (isSentenceEnd(c) || isOpening(c)) return new String[] {"", ""};
    }
    if (isCodeGlue(c)) return null;
    if (!Character.isLetter(c)) return new String[] {null, null};
    int start = wordStart(text, i);
    if (start >= i || gluedToCode(text, start)) return null;
    String previous = normalize(text.substring(start, i));
    if (previous == null) return null;
    return new String[] {scanBeforeWord(text, start), previous};
  }

  /** The word before the word starting at {@code start}: "", null if unknown, or the word. */
  private static String scanBeforeWord(String text, int start) {
    int i = start;
    while (i > 0 && (text.charAt(i - 1) == ' ' || text.charAt(i - 1) == '\t')) i--;
    if (i == 0) return "";
    char c = text.charAt(i - 1);
    if (isSentenceEnd(c) || isOpening(c)) return "";
    if (c == ',' || c == ';' || c == ':') {
      i--;
      while (i > 0 && (text.charAt(i - 1) == ' ' || text.charAt(i - 1) == '\t')) i--;
      if (i == 0) return "";
      c = text.charAt(i - 1);
      if (isSentenceEnd(c) || isOpening(c)) return "";
    }
    if (!Character.isLetter(c) || isCodeGlue(c)) return null;
    int wordStart = wordStart(text, i);
    if (wordStart >= i || gluedToCode(text, wordStart)) return null;
    return normalize(text.substring(wordStart, i));
  }

  private static boolean isBoundary(char c) {
    return isSentenceEnd(c) || c == ',' || c == ';' || c == ':';
  }

  private static boolean isSentenceEnd(char c) {
    return c == '.' || c == '!' || c == '?' || c == '…' || c == '\n';
  }

  private static boolean isOpening(char c) {
    return c == '¿' || c == '¡' || c == '"' || c == '«' || c == '(';
  }

  private static boolean isCodeGlue(char c) {
    return Character.isDigit(c) || c == '@' || c == '_';
  }

  /** A word glued to a digit, @ or _ is part of a code or address, not prose. */
  private static boolean gluedToCode(String text, int start) {
    return start > 0 && isCodeGlue(text.charAt(start - 1));
  }

  private static int wordStart(String text, int end) {
    int start = end;
    while (start > 0) {
      int cp = text.codePointBefore(start);
      if (!Character.isLetter(cp) && cp != '\'' && cp != '’' && cp != '-') break;
      start = text.offsetByCodePoints(start, -1);
    }
    while (start < end && !Character.isLetter(text.codePointAt(start)))
      start = text.offsetByCodePoints(start, 1);
    return start;
  }

  private static void pruneContext(Map<String, Entry> map, String prefix, int maxPerContext) {
    List<Map.Entry<String, Entry>> mine = new ArrayList<>();
    for (Map.Entry<String, Entry> entry : map.entrySet())
      if (entry.getKey().startsWith(prefix)) mine.add(entry);
    if (mine.size() < maxPerContext) return;
    mine.sort(weakestFirst());
    for (int i = 0; i <= mine.size() - maxPerContext; i++) map.remove(mine.get(i).getKey());
  }

  private void pruneAll() {
    pruneMap(pairs, MAX_PAIRS, PRUNE_PAIRS_TO);
    pruneMap(trigrams, MAX_TRIGRAMS, PRUNE_TRIGRAMS_TO);
    pruneMap(words, MAX_WORDS, PRUNE_WORDS_TO);
  }

  private static void pruneMap(Map<String, Entry> map, int max, int pruneTo) {
    if (map.size() <= max) return;
    List<Map.Entry<String, Entry>> all = new ArrayList<>(map.entrySet());
    all.sort(weakestFirst());
    for (int i = 0; i < all.size() - pruneTo; i++) map.remove(all.get(i).getKey());
  }

  private static Comparator<Map.Entry<String, Entry>> weakestFirst() {
    return Comparator.<Map.Entry<String, Entry>>comparingInt(e -> e.getValue().count)
        .thenComparingInt(e -> e.getValue().lastDay)
        .thenComparing(Map.Entry::getKey);
  }

  String serialize() {
    StringBuilder out = new StringBuilder();
    appendLines(out, "P", pairs, false);
    appendLines(out, "T", trigrams, false);
    appendLines(out, "W", words, true);
    return out.toString();
  }

  private static void appendLines(
      StringBuilder out, String kind, Map<String, Entry> map, boolean withDisplay) {
    List<String> keys = new ArrayList<>(map.keySet());
    keys.sort(null);
    for (String key : keys) {
      Entry entry = map.get(key);
      out.append(kind).append('\t').append(key).append('\t');
      if (withDisplay) {
        String word = key.substring(key.lastIndexOf('\t') + 1);
        out.append(entry.display == null ? word : entry.display).append('\t');
      }
      out.append(entry.count)
          .append('\t')
          .append(entry.lastDay)
          .append('\t')
          .append(entry.taps)
          .append('\t')
          .append(entry.ignores)
          .append('\n');
    }
  }

  /**
   * Reads the current format and migrates the change-4 pair format
   * (language, previous, next, count) without losing it: pairs keep their
   * counts and repeated next words become personal words.
   */
  static LearnedWords parse(String stored) {
    LearnedWords learned = new LearnedWords();
    if (stored == null) return learned;
    Map<String, Integer> migratedWords = new HashMap<>();
    for (String line : stored.split("\n")) {
      String[] fields = line.split("\t", -1);
      try {
        if (fields.length == 4 && !"P".equals(fields[0]) && !"T".equals(fields[0])
            && !"W".equals(fields[0])) {
          String next = normalize(fields[2]);
          String previous = fields[1].isEmpty() ? "" : normalize(fields[1]);
          int count = Integer.parseInt(fields[3]);
          if (fields[0].isEmpty() || next == null || previous == null || count <= 0) continue;
          Entry entry = new Entry();
          entry.count = Math.min(count, MAX_COUNT);
          learned.pairs.put(fields[0] + "\t" + previous + "\t" + next, entry);
          migratedWords.merge(
              fields[0] + "\t" + next, entry.count, (a, b) -> Math.min(MAX_COUNT, a + b));
        } else if ("P".equals(fields[0]) && fields.length == 8) {
          String next = normalize(fields[3]);
          String previous = fields[2].isEmpty() ? "" : normalize(fields[2]);
          if (fields[1].isEmpty() || next == null || previous == null) continue;
          learned.pairs.put(
              fields[1] + "\t" + previous + "\t" + next, entryFrom(fields, 4));
        } else if ("T".equals(fields[0]) && fields.length == 9) {
          String next = normalize(fields[4]);
          String previous = fields[3].isEmpty() ? "" : normalize(fields[3]);
          String previousTwo = fields[2].isEmpty() ? "" : normalize(fields[2]);
          if (fields[1].isEmpty() || next == null || previous == null || previousTwo == null)
            continue;
          learned.trigrams.put(
              fields[1] + "\t" + previousTwo + "\t" + previous + "\t" + next,
              entryFrom(fields, 5));
        } else if ("W".equals(fields[0]) && fields.length == 8) {
          String word = normalize(fields[2]);
          if (fields[1].isEmpty() || word == null || !word.equals(normalize(fields[3])))
            continue;
          Entry entry = entryFrom(fields, 4);
          entry.display = fields[3];
          learned.words.put(fields[1] + "\t" + word, entry);
        }
      } catch (NumberFormatException ignored) {
        // A damaged line is dropped, never guessed at.
      }
    }
    for (Map.Entry<String, Integer> migrated : migratedWords.entrySet()) {
      if (learned.words.containsKey(migrated.getKey())) continue;
      Entry entry = new Entry();
      entry.count = migrated.getValue();
      entry.display = migrated.getKey().substring(migrated.getKey().lastIndexOf('\t') + 1);
      learned.words.put(migrated.getKey(), entry);
    }
    learned.pruneAll();
    return learned;
  }

  private static Entry entryFrom(String[] fields, int at) {
    Entry entry = new Entry();
    entry.count = clamp(Integer.parseInt(fields[at]), 0, MAX_COUNT);
    entry.lastDay = Math.max(0, Integer.parseInt(fields[at + 1]));
    entry.taps = clamp(Integer.parseInt(fields[at + 2]), 0, MAX_TAPS);
    entry.ignores = clamp(Integer.parseInt(fields[at + 3]), 0, MAX_IGNORES);
    return entry;
  }

  private static int clamp(int value, int low, int high) {
    return Math.max(low, Math.min(high, value));
  }

}
'''

write_new(JAVA / "LearnedWords.java", LEARNED_WORDS_JAVA)
write_new(
    ROOT / "ui-demo/app/src/test/java/hu/keyboard/proof/LearnedWordsTest.java",
    r'''// SPDX-License-Identifier: GPL-3.0-only
package hu.keyboard.proof;

import static org.junit.Assert.*;

import android.text.InputType;
import android.view.inputmethod.EditorInfo;
import java.util.List;
import org.junit.Test;

public final class LearnedWordsTest {
  private static final int DAY = 1000;

  @Test
  public void learnedPairsBeatFixedAfterTwice() {
    LearnedWords learned = new LearnedWords();
    learned.learnContext("es", null, "hola", "jonás", DAY);
    assertEquals(
        List.of("qué", "buenas", "perdona"),
        learned.suggest("es", null, "hola", false, List.of("qué", "buenas", "perdona"), DAY));
    learned.learnContext("es", null, "hola", "jonás", DAY);
    assertEquals(
        List.of("jonás", "qué", "buenas"),
        learned.suggest("es", null, "hola", false, List.of("qué", "buenas", "perdona"), DAY));
  }

  @Test
  public void twoWordContextBeatsGenericPair() {
    LearnedWords learned = new LearnedWords();
    for (int i = 0; i < 5; i++) learned.learnContext("es", null, "gracias", "otra", DAY);
    learned.learnContext("es", "muchas", "gracias", "por", DAY);
    learned.learnContext("es", "muchas", "gracias", "por", DAY);
    assertEquals(
        "por",
        learned
            .suggest("es", "muchas", "gracias", false, List.of("otra", "vez", "por"), DAY)
            .get(0));
    // Without the first word, the generic pair still leads.
    assertEquals(
        "otra",
        learned.suggest("es", null, "gracias", false, List.of("otra", "vez", "por"), DAY).get(0));
  }

  @Test
  public void recentUseBeatsOldUse() {
    LearnedWords learned = new LearnedWords();
    for (int i = 0; i < 5; i++) learned.learnContext("es", null, "hola", "antes", DAY - 200);
    learned.learnContext("es", null, "hola", "ahora", DAY);
    learned.learnContext("es", null, "hola", "ahora", DAY);
    assertEquals(
        "ahora",
        learned.suggest("es", null, "hola", false, List.of("qué", "buenas", "perdona"), DAY).get(0));
  }

  @Test
  public void tappedProposalRises() {
    LearnedWords learned = new LearnedWords();
    for (int i = 0; i < 3; i++) learned.learnContext("es", null, "hola", "qué", DAY);
    learned.learnContext("es", null, "hola", "vale", DAY);
    learned.learnContext("es", null, "hola", "vale", DAY);
    assertEquals(
        "qué",
        learned.suggest("es", null, "hola", false, List.of("qué", "buenas", "perdona"), DAY).get(0));
    assertTrue(learned.tap("es", null, "hola", "vale", DAY));
    assertEquals(
        "vale",
        learned.suggest("es", null, "hola", false, List.of("qué", "buenas", "perdona"), DAY).get(0));
  }

  @Test
  public void ignoredProposalSinksGraduallyWithoutVanishing() {
    LearnedWords learned = new LearnedWords();
    learned.learnContext("es", null, "hola", "qué", DAY);
    learned.learnContext("es", null, "hola", "qué", DAY);
    List<String> fixed = List.of("qué", "buenas", "perdona");
    assertTrue(learned.ignore("es", null, "hola", "qué", DAY));
    // One pass changes little: it still leads.
    assertEquals("qué", learned.suggest("es", null, "hola", false, fixed, DAY).get(0));
    for (int i = 0; i < 7; i++) learned.ignore("es", null, "hola", "qué", DAY);
    List<String> after = learned.suggest("es", null, "hola", false, fixed, DAY);
    assertEquals("buenas", after.get(0));
    assertTrue(after.contains("qué"));
    // Typing it again forgives part of the ignores.
    learned.learnContext("es", null, "hola", "qué", DAY);
    learned.learnContext("es", null, "hola", "qué", DAY);
    assertEquals("qué", learned.suggest("es", null, "hola", false, fixed, DAY).get(0));
  }

  @Test
  public void repeatedPersonalWordCompletesWithItsCase() {
    LearnedWords learned = new LearnedWords();
    learned.learnContext("es", "hola", "soy", "Jonás", DAY);
    learned.learnContext("es", "hola", "soy", "Jonás", DAY);
    assertTrue(learned.completions("es", "jon", DAY).isEmpty());
    learned.learnContext("es", "hola", "soy", "Jonás", DAY);
    assertEquals(List.of("Jonás"), learned.completions("es", "jon", DAY));
    assertEquals(List.of("Jonás"), learned.completions("es", "jonas", DAY));
    assertTrue(learned.completions("es", "j", DAY).isEmpty());
    assertTrue(learned.completions("en", "jon", DAY).isEmpty());
  }

  @Test
  public void sentenceStartersLearnAndCapitalize() {
    LearnedWords learned = new LearnedWords();
    learned.learnContext("es", "", "", "buenas", DAY);
    learned.learnContext("es", "", "", "buenas", DAY);
    assertEquals(
        List.of("Buenas", "Hola", "Vale"),
        learned.suggest("es", "", "", true, List.of("Hola", "Vale", "Gracias"), DAY));
  }

  @Test
  public void languagesDoNotMix() {
    LearnedWords learned = new LearnedWords();
    learned.learnContext("en", null, "hello", "jonas", DAY);
    learned.learnContext("en", null, "hello", "jonas", DAY);
    assertEquals(
        List.of("qué", "buenas", "perdona"),
        learned.suggest("es", null, "hello", false, List.of("qué", "buenas", "perdona"), DAY));
  }

  @Test
  public void onlyPlainWordsAreCounted() {
    LearnedWords learned = new LearnedWords();
    assertFalse(learned.learnContext("es", null, "hola", "abc123", DAY));
    assertFalse(learned.learnContext("es", null, "hola", "a@b", DAY));
    assertFalse(
        learned.learnContext("es", null, "hola", "una-palabra-demasiado-larga-para-aprender", DAY));
    assertEquals(0, learned.size());
  }

  @Test
  public void dictatedCodesAndAddressesTeachNothing() {
    LearnedWords learned = new LearnedWords();
    learned.learnText("es", "escribe a jonas@ejemplo y el código abc123 vale", DAY);
    assertTrue(learned.completions("es", "jon", DAY).isEmpty());
    assertTrue(learned.completions("es", "eje", DAY).isEmpty());
    assertTrue(learned.completions("es", "abc", DAY).isEmpty());
  }

  @Test
  public void contextReadsTwoWordsAndRejectsCodes() {
    assertArrayEquals(new String[] {"muchas", "gracias"}, LearnedWords.contextWords("Muchas gracias "));
    assertArrayEquals(new String[] {"", "vale"}, LearnedWords.contextWords("Hola. Vale "));
    assertArrayEquals(new String[] {"", ""}, LearnedWords.contextWords(""));
    assertArrayEquals(new String[] {"hola", "gracias"}, LearnedWords.contextWords("Hola, gracias "));
    assertNull(LearnedWords.contextWords("Hola"));
    assertNull(LearnedWords.contextWords("en 2027 "));
    assertNull(LearnedWords.contextWords("escribe a jonas@ejemplo "));
  }

  @Test
  public void lastWordsReadsTripleAndRejectsCodes() {
    assertArrayEquals(
        new String[] {"muchas", "gracias", "por"}, LearnedWords.lastWords("Muchas gracias por "));
    assertArrayEquals(new String[] {"", "hola", "Jonás"}, LearnedWords.lastWords("Hola Jonás "));
    assertArrayEquals(new String[] {"", "", "Vale"}, LearnedWords.lastWords("Vale"));
    assertArrayEquals(new String[] {"hola", "qué"}, LearnedWords.lastPair("Hola qué "));
    assertNull(LearnedWords.lastWords("Hola. "));
    assertNull(LearnedWords.lastWords("hola qué  "));
    assertNull(LearnedWords.lastWords("código abc123 "));
    assertNull(LearnedWords.lastWords("escribe a jonas@ejemplo "));
  }

  @Test
  public void privateFieldsNeverLearnOrShowLearnedWords() {
    int text = InputType.TYPE_CLASS_TEXT;
    assertTrue(LearnedWords.allowedField(text, 0));
    assertFalse(
        LearnedWords.allowedField(text, EditorInfo.IME_FLAG_NO_PERSONALIZED_LEARNING));
    assertFalse(LearnedWords.allowedField(text | InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS, 0));
    assertFalse(LearnedWords.allowedField(text | InputType.TYPE_TEXT_VARIATION_PASSWORD, 0));
    assertFalse(LearnedWords.allowedField(text | InputType.TYPE_TEXT_VARIATION_WEB_PASSWORD, 0));
    assertFalse(LearnedWords.allowedField(text | InputType.TYPE_TEXT_VARIATION_EMAIL_ADDRESS, 0));
    assertFalse(
        LearnedWords.allowedField(text | InputType.TYPE_TEXT_VARIATION_WEB_EMAIL_ADDRESS, 0));
    assertFalse(LearnedWords.allowedField(text | InputType.TYPE_TEXT_VARIATION_URI, 0));
    assertFalse(LearnedWords.allowedField(text | InputType.TYPE_TEXT_VARIATION_PERSON_NAME, 0));
    assertFalse(
        LearnedWords.allowedField(text | InputType.TYPE_TEXT_VARIATION_POSTAL_ADDRESS, 0));
    assertFalse(LearnedWords.allowedField(InputType.TYPE_CLASS_NUMBER, 0));
    assertFalse(LearnedWords.allowedField(InputType.TYPE_CLASS_PHONE, 0));
  }

  @Test
  public void oldPairStoreMigratesWithoutLosingCounts() {
    LearnedWords restored = LearnedWords.parse("es\thola\tjonás\t3\nes\t\tbuenas\t2\nlinea-rota\n");
    assertEquals(
        "jonás",
        restored
            .suggest("es", null, "hola", false, List.of("qué", "buenas", "perdona"), DAY)
            .get(0));
    assertEquals(List.of("jonás"), restored.completions("es", "jon", DAY));
    String serialized = restored.serialize();
    assertTrue(serialized.contains("P\tes\thola\tjonás\t3\t"));
    assertTrue(serialized.contains("W\tes\tjonás\tjonás\t3\t"));
    LearnedWords again = LearnedWords.parse(serialized);
    assertEquals(serialized, again.serialize());
  }

  @Test
  public void storeRoundTripsClearsAndPrunes() {
    LearnedWords learned = new LearnedWords();
    learned.learnContext("es", "muchas", "gracias", "por", DAY);
    learned.learnContext("es", "muchas", "gracias", "por", DAY);
    learned.tap("es", "muchas", "gracias", "por", DAY);
    LearnedWords restored = LearnedWords.parse(learned.serialize() + "linea-rota\n");
    assertEquals(learned.serialize(), restored.serialize());
    restored.clear();
    assertEquals(0, restored.size());
    assertEquals("", restored.serialize());

    for (int i = 0; i < LearnedWords.MAX_PAIRS + 200; i++)
      learned.learnContext("es", "antes" + letters(i), "palabra" + letters(i), "siguiente", DAY);
    assertTrue(
        learned.size()
            <= LearnedWords.MAX_PAIRS + LearnedWords.MAX_TRIGRAMS + LearnedWords.MAX_WORDS);
  }

  private static String letters(int value) {
    StringBuilder out = new StringBuilder();
    int rest = value;
    do {
      out.append((char) ('a' + rest % 26));
      rest /= 26;
    } while (rest > 0);
    return out.toString();
  }
}
''',
)

# Service: storage in its own private preferences file, so learning never
# triggers the settings listener; a version stamp lets the settings screen
# delete the store while the service is alive.
edit(
    service,
    "  private boolean slideBlind;\n",
    """  private boolean slideBlind;
  // Fork change 4: learned next-word pairs, this phone only, never synced.
  private android.content.SharedPreferences learnedPrefs;
  private LearnedWords learned;
  private long learnedVersion = -1;
  private String lastLearnedKey = "";
""",
)
edit(
    service,
    "    settings = new KeyboardSettings(this);\n",
    """    settings = new KeyboardSettings(this);
    learnedPrefs = getSharedPreferences("learned_words_v1", MODE_PRIVATE);
""",
)
edit(
    service,
    '                if ("next_word".equals(k) || "language".equals(k)) refreshStrip();',
    '                if ("next_word".equals(k) || "learn_words".equals(k)\n'
    '                    || "emoji_suggestions".equals(k) || "language".equals(k)) refreshStrip();',
)

# Proposals merge learned pairs over the fixed lists, but learned words are
# never shown in private or no-learning fields.
edit(
    service,
    '      return NextWords.suggest(settings.language(), "", capitalsAtCursor());',
    '      return nextWords("", capitalsAtCursor());',
    marker='nextWords(new String[] {"", ""}',
)
edit(
    service,
    """    return NextWords.suggest(
        settings.language(), previous, previous.isEmpty() && capitalsAtCursor());""",
    """    return nextWords(previous, previous.isEmpty() && capitalsAtCursor());""",
    marker="LearnedWords.contextWords(beforeText.toString())",
)
edit(
    service,
    """  @Override
  public void pickNextWord(String value) {""",
    """  /** Fixed proposals, with this phone's learned pairs first when allowed here. */
  private List<String> nextWords(String previous, boolean capitalize) {
    List<String> fixed = NextWords.suggest(settings.language(), previous, capitalize);
    if (!learningAllowed()) return fixed;
    return learnedWords().suggest(settings.language(), previous, capitalize, fixed);
  }

  /**
   * Fork change 4 hard gate: learning and learned words only in ordinary text
   * fields. Passwords, private or no-personalized-learning fields (Muse),
   * email, URL, numeric, name/address, no-suggestions and emoji search are
   * all out, as are both next-word settings being off.
   */
  private boolean learningAllowed() {
    EditorInfo info = getCurrentInputEditorInfo();
    if (!inputViewActive
        || searching
        || sensitive
        || info == null
        || privateEditor(info)
        || !stripEnabled()
        || !settings.enabled("next_word", true)
        || !settings.enabled("learn_words", true)) return false;
    if ((info.inputType & InputType.TYPE_MASK_CLASS) != InputType.TYPE_CLASS_TEXT
        || (info.inputType & InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS) != 0) return false;
    int variation = info.inputType & InputType.TYPE_MASK_VARIATION;
    return variation != InputType.TYPE_TEXT_VARIATION_EMAIL_ADDRESS
        && variation != InputType.TYPE_TEXT_VARIATION_WEB_EMAIL_ADDRESS
        && variation != InputType.TYPE_TEXT_VARIATION_URI
        && variation != InputType.TYPE_TEXT_VARIATION_PERSON_NAME
        && variation != InputType.TYPE_TEXT_VARIATION_POSTAL_ADDRESS;
  }

  private LearnedWords learnedWords() {
    long version = learnedPrefs.getLong("version", 0);
    if (learned == null || version != learnedVersion) {
      learned = LearnedWords.parse(learnedPrefs.getString("pairs", ""));
      learnedVersion = version;
    }
    return learned;
  }

  private void saveLearned() {
    long version = Math.max(System.currentTimeMillis(), learnedVersion + 1);
    learnedVersion = version;
    learnedPrefs
        .edit()
        .putString("pairs", learned.serialize())
        .putLong("version", version)
        .apply();
  }

  /** Counts the pair just finished at the cursor, once per position. */
  private void learnFromCursor() {
    if (!learningAllowed()) return;
    InputConnection ic = getCurrentInputConnection();
    if (ic == null) return;
    CharSequence before = ic.getTextBeforeCursor(160, 0);
    String[] pair = LearnedWords.lastPair(before == null ? null : before.toString());
    if (pair == null) return;
    SurroundingText text = ic.getSurroundingText(0, 0, 0);
    int cursor =
        text == null || text.getOffset() < 0 ? -1 : text.getOffset() + text.getSelectionEnd();
    String key = cursor + "|" + settings.language() + "|" + pair[0] + "|" + pair[1];
    if (key.equals(lastLearnedKey)) return;
    lastLearnedKey = key;
    if (learnedWords().learn(settings.language(), pair[0], pair[1])) saveLearned();
  }

  @Override
  public void pickNextWord(String value) {""",
    marker="private List<String> nextWords(",
)

# Learning hooks: word boundaries while typing, strip picks, next-word picks,
# enter, symbol keys and dictation. Paste offers never teach.
edit(
    service,
    """    if (value.equals(" ") && doubleSpacePeriod()) return;
    composition.type(value, x, y);""",
    """    if (value.equals(" ") && doubleSpacePeriod()) return;
    composition.type(value, x, y);
    if (!value.codePoints().allMatch(Character::isLetter)) learnFromCursor();""",
)
edit(
    service,
    """    composition.finish();
    InputConnection ic = getCurrentInputConnection();
    if (ic != null) ic.commitText(value, 1);
  }

  @Override
  public void delete() {""",
    """    composition.finish();
    InputConnection ic = getCurrentInputConnection();
    if (ic != null) ic.commitText(value, 1);
    learnFromCursor();
  }

  @Override
  public void delete() {""",
)
edit(
    service,
    """    ic.commitText(prefix + value + " ", 1);
    updateShift();
    refreshStrip();""",
    """    ic.commitText(prefix + value + " ", 1);
    learnFromCursor();
    updateShift();
    refreshStrip();""",
    marker="String[] tapContext",
)
edit(
    service,
    """    if (value != null) {
      composition.pick(value);
      return;
    }""",
    """    if (value != null) {
      composition.pick(value);
      learnFromCursor();
      return;
    }""",
    marker="learnedWords().tapWord(settings.language(), value, today())",
)
edit(
    service,
    """    composition.finish();
    InputConnection ic = getCurrentInputConnection();
    EditorInfo info = getCurrentInputEditorInfo();
    if (ic == null || info == null) return;""",
    """    composition.finish();
    learnFromCursor();
    InputConnection ic = getCurrentInputConnection();
    EditorInfo info = getCurrentInputEditorInfo();
    if (ic == null || info == null) return;""",
)
edit(
    service,
    """      String value = dictated(text);
      if (value.isEmpty()) ic.finishComposingText();
      else ic.commitText(value, 1);""",
    """      String value = dictated(text);
      if (value.isEmpty()) ic.finishComposingText();
      else {
        ic.commitText(value, 1);
        if (learningAllowed() && learnedWords().learnText(settings.language(), value))
          saveLearned();
      }""",
    marker="learnedWords().learnText(settings.language(), value, today())",
)

# Setting and delete row, next to the next-word toggle, on by default.
edit(
    settings,
    """    toggle(getString(R.string.next_word), "next_word", true);
    note(
        getString(R.string.next_word_note));""",
    """    toggle(getString(R.string.next_word), "next_word", true);
    note(
        getString(R.string.next_word_note));
    toggle(getString(R.string.emoji_suggestions), "emoji_suggestions", true);
    note(
        getString(R.string.emoji_suggestions_note));
    toggle(getString(R.string.learn_words), "learn_words", true);
    note(
        getString(R.string.learn_words_note));
    row(
        getString(R.string.learn_words_clear),
        "",
        getString(R.string.learn_words_clear_note),
        () ->
            confirm(
                getString(R.string.learn_words_clear),
                getString(R.string.learn_words_clear_message),
                () -> {
                  getSharedPreferences("learned_words_v1", MODE_PRIVATE)
                      .edit()
                      .remove("pairs")
                      .putLong("version", System.currentTimeMillis())
                      .apply();
                  Toast.makeText(this, getString(R.string.learn_words_cleared), Toast.LENGTH_SHORT)
                      .show();
                }),
        false);""",
)

LEARN_LOCALES = {
    "values": {
        "learn_words": "Learn from my typing",
        "learn_words_note": "Counts which words you usually type after the previous one or two, which words you repeat and which suggestions you tap or ignore, only on this phone, to improve suggestions. Recent use counts more. Nothing is sent anywhere or synced: each phone learns on its own and a new phone starts from zero. Never learns in passwords, private or no-learning fields, email or web addresses. Turning this off stops learning and stops using what was learned, without deleting it.",
        "learn_words_clear": "Delete learned words",
        "learn_words_clear_note": "Removes learned words, contexts and suggestion choices on this phone",
        "learn_words_clear_message": "The learned words, contexts and suggestion choices on this phone will be deleted. Fixed suggestions stay.",
        "learn_words_cleared": "Learned words deleted",
    },
    "values-es": {
        "learn_words": "Aprender de mi escritura",
        "learn_words_note": "Cuenta qué palabras sueles escribir tras la anterior o las dos anteriores, qué palabras repites y qué sugerencias tocas o ignoras, solo en este móvil, para mejorar las sugerencias. Lo reciente cuenta más. No se manda a ningún sitio ni se sincroniza: cada móvil aprende por su cuenta y un móvil nuevo empieza de cero. Nunca aprende en contraseñas, campos privados o sin aprendizaje, correo ni direcciones web. Apagarlo deja de aprender y de usar lo aprendido, sin borrarlo.",
        "learn_words_clear": "Borrar lo aprendido",
        "learn_words_clear_note": "Elimina palabras, contextos y elecciones de sugerencias aprendidos en este móvil",
        "learn_words_clear_message": "Se borrarán las palabras, contextos y elecciones de sugerencias aprendidos en este móvil. Las sugerencias fijas se quedan.",
        "learn_words_cleared": "Lo aprendido está borrado",
    },
    "values-hu": {
        "learn_words": "Tanulás az írásomból",
        "learn_words_note": "Megszámolja, mely szavakat írod általában az előző egy vagy két szó után, mely szavakat ismételsz, és mely javaslatokra koppintasz vagy melyeket hagyod figyelmen kívül, csak ezen a telefonon, a javaslatok javítására. A friss használat többet számít. Semmit nem küld sehová és nem szinkronizál: minden telefon külön tanul, és egy új telefon nulláról indul. Soha nem tanul jelszavakban, privát vagy tanulásmentes mezőkben, e-mailben vagy webcímekben. Kikapcsolva a tanulás és a tanultak használata is leáll, törlés nélkül.",
        "learn_words_clear": "Tanult szavak törlése",
        "learn_words_clear_note": "Eltávolítja az ezen a telefonon tanult szavakat, környezeteket és javaslatválasztásokat",
        "learn_words_clear_message": "Az ezen a telefonon tanult szavak, környezetek és javaslatválasztások törlődnek. A rögzített javaslatok megmaradnak.",
        "learn_words_cleared": "A tanult szavak törölve",
    },
    "values-de": {
        "learn_words": "Aus meinem Schreiben lernen",
        "learn_words_note": "Zählt nur auf diesem Telefon, welche Wörter du meist nach dem vorigen oder den zwei vorigen schreibst, welche Wörter du wiederholst und welche Vorschläge du antippst oder übergehst, um die Vorschläge zu verbessern. Frische Nutzung zählt mehr. Nichts wird gesendet oder synchronisiert: Jedes Telefon lernt für sich, und ein neues Telefon fängt bei null an. Lernt nie in Passwörtern, privaten oder lernfreien Feldern, E-Mail- oder Webadressen. Ausschalten beendet Lernen und Nutzung des Gelernten, ohne es zu löschen.",
        "learn_words_clear": "Gelernte Wörter löschen",
        "learn_words_clear_note": "Entfernt gelernte Wörter, Kontexte und Vorschlagsauswahlen auf diesem Telefon",
        "learn_words_clear_message": "Die auf diesem Telefon gelernten Wörter, Kontexte und Vorschlagsauswahlen werden gelöscht. Die festen Vorschläge bleiben.",
        "learn_words_cleared": "Gelernte Wörter gelöscht",
    },
    "values-fr": {
        "learn_words": "Apprendre de ma frappe",
        "learn_words_note": "Compte, uniquement sur ce téléphone, quels mots vous tapez habituellement après le mot précédent ou les deux précédents, quels mots vous répétez et quelles suggestions vous touchez ou ignorez, pour améliorer les suggestions. L’usage récent compte davantage. Rien n’est envoyé ni synchronisé : chaque téléphone apprend de son côté et un nouveau téléphone repart de zéro. N’apprend jamais dans les mots de passe, les champs privés ou sans apprentissage, les e-mails ou les adresses web. Désactiver arrête l’apprentissage et l’usage de ce qui a été appris, sans l’effacer.",
        "learn_words_clear": "Effacer les mots appris",
        "learn_words_clear_note": "Supprime les mots, contextes et choix de suggestions appris sur ce téléphone",
        "learn_words_clear_message": "Les mots, contextes et choix de suggestions appris sur ce téléphone seront effacés. Les suggestions fixes restent.",
        "learn_words_cleared": "Mots appris effacés",
    },
    "values-it": {
        "learn_words": "Impara da ciò che scrivo",
        "learn_words_note": "Conta, solo su questo telefono, quali parole scrivi di solito dopo la precedente o le due precedenti, quali parole ripeti e quali suggerimenti tocchi o ignori, per migliorare i suggerimenti. L’uso recente conta di più. Nulla viene inviato o sincronizzato: ogni telefono impara per conto suo e un telefono nuovo riparte da zero. Non impara mai in password, campi privati o senza apprendimento, e-mail o indirizzi web. Disattivandolo, apprendimento e uso di ciò che è stato imparato si fermano, senza cancellarlo.",
        "learn_words_clear": "Cancella le parole imparate",
        "learn_words_clear_note": "Rimuove parole, contesti e scelte di suggerimenti imparati su questo telefono",
        "learn_words_clear_message": "Le parole, i contesti e le scelte di suggerimenti imparati su questo telefono saranno cancellati. I suggerimenti fissi restano.",
        "learn_words_cleared": "Parole imparate cancellate",
    },
    "values-pt-rBR": {
        "learn_words": "Aprender com a minha escrita",
        "learn_words_note": "Conta, só neste telemóvel, que palavras costumas escrever depois da anterior ou das duas anteriores, que palavras repetes e que sugestões tocas ou ignoras, para melhorar as sugestões. O uso recente conta mais. Nada é enviado nem sincronizado: cada telemóvel aprende por si e um telemóvel novo começa do zero. Nunca aprende em senhas, campos privados ou sem aprendizagem, e-mail ou endereços web. Desligar para de aprender e de usar o aprendido, sem o apagar.",
        "learn_words_clear": "Apagar o aprendido",
        "learn_words_clear_note": "Remove palavras, contextos e escolhas de sugestões aprendidos neste telemóvel",
        "learn_words_clear_message": "As palavras, contextos e escolhas de sugestões aprendidos neste telemóvel serão apagados. As sugestões fixas ficam.",
        "learn_words_cleared": "O aprendido foi apagado",
    },
    "values-pl": {
        "learn_words": "Ucz się z mojego pisania",
        "learn_words_note": "Liczy tylko na tym telefonie, jakie słowa zwykle piszesz po poprzednim lub dwóch poprzednich, jakie słowa powtarzasz i które podpowiedzi wybierasz lub pomijasz, aby ulepszyć podpowiedzi. Niedawne użycie liczy się bardziej. Nic nie jest wysyłane ani synchronizowane: każdy telefon uczy się osobno, a nowy telefon zaczyna od zera. Nigdy nie uczy się w hasłach, polach prywatnych lub bez uczenia, e-mailach ani adresach internetowych. Wyłączenie zatrzymuje uczenie i używanie nauczonego, bez usuwania go.",
        "learn_words_clear": "Usuń nauczone słowa",
        "learn_words_clear_note": "Usuwa nauczone słowa, konteksty i wybory podpowiedzi na tym telefonie",
        "learn_words_clear_message": "Nauczone słowa, konteksty i wybory podpowiedzi na tym telefonie zostaną usunięte. Stałe podpowiedzi zostają.",
        "learn_words_cleared": "Nauczone słowa usunięte",
    },
    "values-nl": {
        "learn_words": "Leren van mijn typen",
        "learn_words_note": "Telt alleen op deze telefoon welke woorden je meestal na het vorige of de twee vorige typt, welke woorden je herhaalt en welke suggesties je aantikt of negeert, om de suggesties te verbeteren. Recent gebruik telt zwaarder. Niets wordt verzonden of gesynchroniseerd: elke telefoon leert apart en een nieuwe telefoon begint vanaf nul. Leert nooit in wachtwoorden, privé- of leervrije velden, e-mail- of webadressen. Uitschakelen stopt het leren en het gebruik van het geleerde, zonder het te wissen.",
        "learn_words_clear": "Geleerde woorden wissen",
        "learn_words_clear_note": "Verwijdert geleerde woorden, contexten en suggestiekeuzes op deze telefoon",
        "learn_words_clear_message": "De op deze telefoon geleerde woorden, contexten en suggestiekeuzes worden gewist. De vaste suggesties blijven.",
        "learn_words_cleared": "Geleerde woorden gewist",
    },
}

for folder, values in LEARN_LOCALES.items():
    path = MAIN / "res" / folder / "strings.xml"
    text = path.read_text(encoding="utf-8")
    additions = "".join(
        f'    <string name="{key}">"{values[key]}"</string>\n'
        for key in (
            "learn_words",
            "learn_words_note",
            "learn_words_clear",
            "learn_words_clear_note",
            "learn_words_clear_message",
            "learn_words_cleared",
        )
        if f'name="{key}"' not in text
    )
    if additions:
        if "</resources>" not in text:
            raise SystemExit(f"PATCH ANCHOR MISSING in {folder}/strings.xml: </resources>")
        path.write_text(text.replace("</resources>", additions + "</resources>", 1), encoding="utf-8")
        changed.append(str(path.relative_to(ROOT)))


# ------------------------------------------------- suggestion quote marks
# iOS shows the typed word itself in curly double quotes in Spanish (and
# Italian); upstream wraps those two in guillemets. French keeps « » with its
# narrow spaces, as iOS does there, and the low-opening languages are already
# right. Only the suggestion strip is touched, never settings text.
languages = JAVA / "Languages.java"
edit(
    languages,
    """        case "es":
        case "it":
          return "\\u00ab" + word + "\\u00bb";
""",
    "        // Fork: es/it fall through to the curly quotes below, as iOS shows them.\n",
)
edit(
    ROOT / "ui-demo/app/src/test/java/hu/keyboard/proof/SuggestionQuoteTest.java",
    """  @Test public void romanceLanguagesUseGuillemets() {
    assertEquals("«\u202fcafé\u202f»", quote("fr", "café"));
    assertEquals("«hola»", quote("es", "hola"));
    assertEquals("«ciao»", quote("it", "ciao"));
  }""",
    """  @Test public void romanceLanguagesUseGuillemets() {
    assertEquals("«\u202fcafé\u202f»", quote("fr", "café"));
    // Fork: Spanish and Italian show the typed word in curly quotes, as iOS does.
    assertEquals("\\u201chola\\u201d", quote("es", "hola"));
    assertEquals("\\u201cciao\\u201d", quote("it", "ciao"));
  }""",
)


# ---------------------------------------------------------------- privacy doc
privacy = ROOT / "PRIVACY.md"
edit(
    privacy,
    "| Optional clipboard suggestion | Reads the Android clipboard locally; off by default |",
    "| Optional clipboard suggestion | Reads the Android clipboard locally; off by default. "
    "Only hashed identities and copy/expiry times are remembered privately so old or "
    "already pasted content is not offered again after an update; no copied content is stored |\n"
    "| Optional recent-screenshot offer (fork change) | Photo permission only when enabled; "
    "reads only the latest screenshot from the last 90 seconds, locally, with no history |",
)
edit(
    privacy,
    "reads only the latest screenshot from the last 90 seconds, locally, with no history |",
    "reads only the latest screenshot from the last 90 seconds, locally, with no history |\n"
    "| Next-word suggestions (fork change) | Fixed word lists per language, locally; "
    "optional on-device learning (on by default) counts word pairs in private app "
    "storage on this phone only, never in password, private or no-learning, email "
    "or URL fields; nothing is sent or synced, and it can be deleted in settings |",
    marker="two-word contexts",
)


edit(
    privacy,
    "analytics or account system. It does not intentionally persist a typing history,\n"
    "passwords, audio or recognized speech.",
    "analytics or account system. Apart from the optional learned word-pair counts "
    "described above, it does not intentionally persist a typing history,\n"
    "passwords, audio or recognized speech.",
    marker="optional learned word counts",
)
edit(
    privacy,
    "Preferences store settings and recent emoji.",
    "Preferences store settings and recent emoji. Learned word-pair counts, when "
    "learning is enabled, are kept in a separate private preferences file on this "
    "phone only; each phone learns its own, nothing is synced, and the settings "
    "screen can delete them.",
    marker="Learned word counts, when",
)


# ---------------------------------------------------------------- change 5: emoji suggestions
# iOS-style: a word with a clear emoji (feliz, amor, cumpleaños, café...)
# offers that emoji in one strip slot; tapping it replaces the word, as iOS
# does. After the word and a space it can sit beside the next-word proposals
# (at most one emoji slot, never covering them all) and tapping it replaces
# the finished word. Fixed maps per typing language, Spanish fullest and a
# common-words set in the other eight: no network, no learning, nothing
# stored, and accents/case do not matter (cafe = café, Corazon = corazón).
# Never in password, private or no-learning fields (so not in Muse either,
# unlike the generic next-word lists), email, URL, numeric, name/address,
# no-suggestions or emoji-search fields. A paste offer still owns the strip.

EMOJI_SUGGESTIONS_JAVA = r"""// SPDX-License-Identifier: GPL-3.0-only
package hu.keyboard.proof;

import java.text.Normalizer;
import java.util.HashMap;
import java.util.Locale;
import java.util.Map;

/**
 * Fork change 5: iOS-style emoji suggestions from fixed word maps per typing
 * language. Lookup ignores case and accents, so "cafe", "café" and "CAFÉ"
 * all offer the same emoji. Nothing is learned or stored.
 */
final class EmojiSuggestions {
  private static final Map<String, String> DATA =
      Map.ofEntries(
        Map.entry("es", "feliz=😊 contento=😊 contenta=😊 alegría=😄 alegre=😄 triste=😢 llorar=😭 lágrimas=😭 risa=😂 reír=😂 carcajada=🤣 enfadado=😠 enfadada=😠 enojado=😠 cabreado=😡 miedo=😨 asustado=😱 asustada=😱 sorpresa=😲 sorprendido=😲 enamorado=😍 enamorada=😍 amor=❤️ corazón=❤️ beso=😘 abrazo=🤗 gracias=🙏 perdón=🙏 suerte=🍀 sueño=😴 cansado=😩 cansada=😩 dormido=😴 vergüenza=🙈 loco=🤪 loca=🤪 listo=🤓 guapo=😎 guapa=😍 enfermo=🤒 enferma=🤒 dolor=🤕 fiebre=🌡️ resfriado=🤧 mareo=😵 muerto=💀 bebé=👶 niño=👦 niña=👧 hombre=👨 mujer=👩 madre=👩 padre=👨 abuelo=👴 abuela=👵 familia=👨‍👩‍👧 amigos=👯 novio=💑 novia=💑 pareja=💑 boda=💍 matrimonio=💒 cumpleaños=🎂 fiesta=🎉 regalo=🎁 navidad=🎄 vacaciones=🏖️ playa=🏖️ viaje=✈️ perro=🐶 gato=🐱 pájaro=🐦 pez=🐟 caballo=🐴 vaca=🐮 cerdo=🐷 pollo=🐔 pato=🦆 conejo=🐰 ratón=🐭 oso=🐻 león=🦁 tigre=🐯 mono=🐵 elefante=🐘 jirafa=🦒 cebra=🦓 tortuga=🐢 serpiente=🐍 rana=🐸 mariposa=🦋 abeja=🐝 hormiga=🐜 araña=🕷️ pulpo=🐙 ballena=🐳 tiburón=🦈 pingüino=🐧 búho=🦉 zorro=🦊 lobo=🐺 ciervo=🦌 cabra=🐐 oveja=🐑 café=☕ té=🍵 cerveza=🍺 vino=🍷 agua=💧 leche=🥛 zumo=🧃 refresco=🥤 pizza=🍕 hamburguesa=🍔 patatas=🍟 bocadillo=🥪 taco=🌮 burrito=🌯 sushi=🍣 pasta=🍝 arroz=🍚 pan=🍞 queso=🧀 huevo=🥚 carne=🥩 pescado=🐟 fruta=🍎 manzana=🍎 pera=🍐 plátano=🍌 naranja=🍊 limón=🍋 fresa=🍓 uva=🍇 sandía=🍉 melón=🍈 piña=🍍 mango=🥭 aguacate=🥑 tomate=🍅 patata=🥔 zanahoria=🥕 maíz=🌽 chocolate=🍫 caramelo=🍬 helado=🍦 tarta=🍰 pastel=🍰 galleta=🍪 palomitas=🍿 desayuno=🍳 cena=🍽️ comida=🍽️ hambre=😋 rico=😋 sol=☀️ luna=🌙 estrella=⭐ nube=☁️ lluvia=🌧️ nieve=❄️ viento=💨 tormenta=⛈️ trueno=⚡ relámpago=⚡ fuego=🔥 mar=🌊 ola=🌊 montaña=⛰️ bosque=🌲 árbol=🌳 flor=🌸 rosa=🌹 girasol=🌻 hoja=🍃 tierra=🌍 mundo=🌍 cielo=🌌 arcoíris=🌈 calor=🥵 frío=🥶 primavera=🌸 verano=☀️ otoño=🍂 invierno=❄️ casa=🏠 coche=🚗 moto=🏍️ bici=🚲 bicicleta=🚲 autobús=🚌 tren=🚆 avión=✈️ barco=🚢 teléfono=📱 móvil=📱 ordenador=💻 portátil=💻 tele=📺 televisión=📺 cámara=📷 foto=📸 música=🎵 canción=🎶 guitarra=🎸 piano=🎹 libro=📖 escuela=🏫 trabajo=💼 dinero=💶 euro=💶 banco=🏦 hospital=🏥 iglesia=⛪ hotel=🏨 tienda=🏪 restaurante=🍽️ cine=🎬 fútbol=⚽ baloncesto=🏀 tenis=🎾 deporte=🏃 correr=🏃 nadar=🏊 gimnasio=🏋️ juego=🎮 videojuego=🎮 pelota=⚽ hoy=📅 mañana=🌅 noche=🌙 día=☀️ hora=🕐 reloj=⌚ calendario=📅 sí=✅ vale=👌 perfecto=👌 bien=👍 mal=👎 aplausos=👏 mano=✋ ojos=👀 ojo=👁️ boca=👄 cerebro=🧠 idea=💡 pregunta=❓ aviso=⚠️ peligro=⚠️ prohibido=🚫 gratis=🆓 nuevo=🆕 hola=👋 adiós=👋 salud=🏥"),
        Map.entry("en", "love=❤️ heart=❤️ happy=😊 glad=😊 sad=😢 angry=😠 tired=😩 sick=🤒 thanks=🙏 thank=🙏 birthday=🎂 fire=🔥 coffee=☕ tea=🍵 beer=🍺 wine=🍷 pizza=🍕 dog=🐶 cat=🐱 bird=🐦 fish=🐟 horse=🐴 sun=☀️ moon=🌙 star=⭐ rain=🌧️ snow=❄️ wind=💨 house=🏠 car=🚗 phone=📱 music=🎵 book=📖 money=💵 work=💼 school=🏫 party=🎉 gift=🎁 christmas=🎄 beach=🏖️ travel=✈️ plane=✈️ football=⚽ soccer=⚽ flower=🌸 tree=🌳 sea=🌊 mountain=⛰️ baby=👶 family=👨‍👩‍👧 friend=🤝 friends=👯 yes=✅ no=❌ good=👍 bad=👎 kiss=😘 hug=🤗 laugh=😂 cry=😭 fear=😨 surprise=😲 luck=🍀 sleep=😴 food=🍽️ hungry=😋 thirsty=🥤 apple=🍎 banana=🍌 cheese=🧀 bread=🍞 egg=🥚 chocolate=🍫 icecream=🍦 cake=🍰 hello=👋 wedding=💍 holiday=🏖️ vacation=🏖️"),
        Map.entry("de", "liebe=❤️ herz=❤️ glücklich=😊 froh=😊 traurig=😢 wütend=😠 müde=😩 krank=🤒 danke=🙏 geburtstag=🎂 feuer=🔥 kaffee=☕ tee=🍵 bier=🍺 wein=🍷 pizza=🍕 hund=🐶 katze=🐱 vogel=🐦 fisch=🐟 pferd=🐴 sonne=☀️ mond=🌙 stern=⭐ regen=🌧️ schnee=❄️ wind=💨 haus=🏠 auto=🚗 handy=📱 telefon=📱 musik=🎵 buch=📖 geld=💶 arbeit=💼 schule=🏫 party=🎉 geschenk=🎁 weihnachten=🎄 strand=🏖️ reise=✈️ flugzeug=✈️ fußball=⚽ blume=🌸 baum=🌳 meer=🌊 berg=⛰️ baby=👶 familie=👨‍👩‍👧 freund=🤝 ja=✅ nein=❌ gut=👍 schlecht=👎 kuss=😘 umarmung=🤗 lachen=😂 weinen=😭 angst=😨 überraschung=😲 glück=🍀 schlaf=😴 essen=🍽️ hunger=😋 durst=🥤 apfel=🍎 banane=🍌 käse=🧀 brot=🍞 ei=🥚 schokolade=🍫 eis=🍦 kuchen=🍰 hallo=👋 hochzeit=💍 urlaub=🏖️"),
        Map.entry("fr", "amour=❤️ coeur=❤️ heureux=😊 contente=😊 content=😊 triste=😢 colère=😠 fatigué=😩 malade=🤒 merci=🙏 anniversaire=🎂 feu=🔥 café=☕ thé=🍵 bière=🍺 vin=🍷 pizza=🍕 chien=🐶 chat=🐱 oiseau=🐦 poisson=🐟 cheval=🐴 soleil=☀️ lune=🌙 étoile=⭐ pluie=🌧️ neige=❄️ vent=💨 maison=🏠 voiture=🚗 téléphone=📱 musique=🎵 livre=📖 argent=💶 travail=💼 école=🏫 fête=🎉 cadeau=🎁 noël=🎄 plage=🏖️ voyage=✈️ avion=✈️ football=⚽ fleur=🌸 arbre=🌳 mer=🌊 montagne=⛰️ bébé=👶 famille=👨‍👩‍👧 ami=🤝 oui=✅ non=❌ bien=👍 mal=👎 bisou=😘 câlin=🤗 rire=😂 pleurer=😭 peur=😨 surprise=😲 chance=🍀 sommeil=😴 manger=🍽️ faim=😋 soif=🥤 pomme=🍎 banane=🍌 fromage=🧀 pain=🍞 oeuf=🥚 chocolat=🍫 glace=🍦 gâteau=🍰 bonjour=👋 mariage=💍 vacances=🏖️"),
        Map.entry("it", "amore=❤️ cuore=❤️ felice=😊 contento=😊 triste=😢 arrabbiato=😠 stanco=😩 malato=🤒 grazie=🙏 compleanno=🎂 fuoco=🔥 caffè=☕ tè=🍵 birra=🍺 vino=🍷 pizza=🍕 cane=🐶 gatto=🐱 uccello=🐦 pesce=🐟 cavallo=🐴 sole=☀️ luna=🌙 stella=⭐ pioggia=🌧️ neve=❄️ vento=💨 casa=🏠 auto=🚗 telefono=📱 musica=🎵 libro=📖 soldi=💶 lavoro=💼 scuola=🏫 festa=🎉 regalo=🎁 natale=🎄 spiaggia=🏖️ viaggio=✈️ aereo=✈️ calcio=⚽ fiore=🌸 albero=🌳 mare=🌊 montagna=⛰️ bambino=👶 famiglia=👨‍👩‍👧 amico=🤝 sì=✅ no=❌ bene=👍 male=👎 bacio=😘 abbraccio=🤗 ridere=😂 piangere=😭 paura=😨 sorpresa=😲 fortuna=🍀 sonno=😴 mangiare=🍽️ fame=😋 sete=🥤 mela=🍎 banana=🍌 formaggio=🧀 pane=🍞 uovo=🥚 cioccolato=🍫 gelato=🍦 torta=🍰 ciao=👋 matrimonio=💍 vacanze=🏖️"),
        Map.entry("pt", "amor=❤️ coração=❤️ feliz=😊 contente=😊 triste=😢 zangado=😠 cansado=😩 doente=🤒 obrigado=🙏 obrigada=🙏 aniversário=🎂 fogo=🔥 café=☕ chá=🍵 cerveja=🍺 vinho=🍷 pizza=🍕 cachorro=🐶 cão=🐶 gato=🐱 pássaro=🐦 peixe=🐟 cavalo=🐴 sol=☀️ lua=🌙 estrela=⭐ chuva=🌧️ neve=❄️ vento=💨 casa=🏠 carro=🚗 telefone=📱 música=🎵 livro=📖 dinheiro=💶 trabalho=💼 escola=🏫 festa=🎉 presente=🎁 natal=🎄 praia=🏖️ viagem=✈️ avião=✈️ futebol=⚽ flor=🌸 árvore=🌳 mar=🌊 montanha=⛰️ bebê=👶 família=👨‍👩‍👧 amigo=🤝 sim=✅ não=❌ bem=👍 mal=👎 beijo=😘 abraço=🤗 rir=😂 chorar=😭 medo=😨 surpresa=😲 sorte=🍀 sono=😴 comer=🍽️ fome=😋 sede=🥤 maçã=🍎 banana=🍌 queijo=🧀 pão=🍞 ovo=🥚 chocolate=🍫 sorvete=🍦 bolo=🍰 olá=👋 casamento=💍 férias=🏖️"),
        Map.entry("pl", "miłość=❤️ serce=❤️ szczęśliwy=😊 wesoły=😊 smutny=😢 zły=😠 zmęczony=😩 chory=🤒 dziękuję=🙏 urodziny=🎂 ogień=🔥 kawa=☕ herbata=🍵 piwo=🍺 wino=🍷 pizza=🍕 pies=🐶 kot=🐱 ptak=🐦 ryba=🐟 koń=🐴 słońce=☀️ księżyc=🌙 gwiazda=⭐ deszcz=🌧️ śnieg=❄️ wiatr=💨 dom=🏠 samochód=🚗 telefon=📱 muzyka=🎵 książka=📖 pieniądze=💶 praca=💼 szkoła=🏫 impreza=🎉 prezent=🎁 święta=🎄 plaża=🏖️ podróż=✈️ samolot=✈️ piłka=⚽ kwiat=🌸 drzewo=🌳 morze=🌊 góra=⛰️ dziecko=👶 rodzina=👨‍👩‍👧 przyjaciel=🤝 tak=✅ nie=❌ dobrze=👍 źle=👎 pocałunek=😘 uścisk=🤗 śmiech=😂 płacz=😭 strach=😨 niespodzianka=😲 szczęście=🍀 sen=😴 jedzenie=🍽️ głód=😋 pragnienie=🥤 jabłko=🍎 banan=🍌 ser=🧀 chleb=🍞 jajko=🥚 czekolada=🍫 lody=🍦 ciasto=🍰 cześć=👋 ślub=💍 wakacje=🏖️"),
        Map.entry("nl", "liefde=❤️ hart=❤️ gelukkig=😊 blij=😊 verdrietig=😢 boos=😠 moe=😩 ziek=🤒 bedankt=🙏 verjaardag=🎂 vuur=🔥 koffie=☕ thee=🍵 bier=🍺 wijn=🍷 pizza=🍕 hond=🐶 kat=🐱 vogel=🐦 vis=🐟 paard=🐴 zon=☀️ maan=🌙 ster=⭐ regen=🌧️ sneeuw=❄️ wind=💨 huis=🏠 auto=🚗 telefoon=📱 muziek=🎵 boek=📖 geld=💶 werk=💼 school=🏫 feest=🎉 cadeau=🎁 kerst=🎄 strand=🏖️ reis=✈️ vliegtuig=✈️ voetbal=⚽ bloem=🌸 boom=🌳 zee=🌊 berg=⛰️ baby=👶 familie=👨‍👩‍👧 vriend=🤝 ja=✅ nee=❌ goed=👍 slecht=👎 kus=😘 knuffel=🤗 lachen=😂 huilen=😭 angst=😨 verrassing=😲 geluk=🍀 slaap=😴 eten=🍽️ honger=😋 dorst=🥤 appel=🍎 banaan=🍌 kaas=🧀 brood=🍞 ei=🥚 chocolade=🍫 ijs=🍦 taart=🍰 hallo=👋 huwelijk=💍 vakantie=🏖️"),
        Map.entry("hu", "szerelem=❤️ szív=❤️ boldog=😊 vidám=😊 szomorú=😢 dühös=😠 fáradt=😩 beteg=🤒 köszönöm=🙏 születésnap=🎂 tűz=🔥 kávé=☕ tea=🍵 sör=🍺 bor=🍷 pizza=🍕 kutya=🐶 macska=🐱 madár=🐦 hal=🐟 ló=🐴 nap=☀️ hold=🌙 csillag=⭐ eső=🌧️ hó=❄️ szél=💨 ház=🏠 autó=🚗 telefon=📱 zene=🎵 könyv=📖 pénz=💶 munka=💼 iskola=🏫 buli=🎉 ajándék=🎁 karácsony=🎄 strand=🏖️ utazás=✈️ repülő=✈️ foci=⚽ virág=🌸 fa=🌳 tenger=🌊 hegy=⛰️ baba=👶 család=👨‍👩‍👧 barát=🤝 igen=✅ nem=❌ jó=👍 rossz=👎 puszi=😘 ölelés=🤗 nevetés=😂 sírás=😭 félelem=😨 meglepetés=😲 szerencse=🍀 alvás=😴 evés=🍽️ éhség=😋 szomjúság=🥤 alma=🍎 banán=🍌 sajt=🧀 kenyér=🍞 tojás=🥚 csokoládé=🍫 fagylalt=🍦 torta=🍰 szia=👋 esküvő=💍 nyaralás=🏖️"));

  private static final Map<String, Map<String, String>> PARSED = new HashMap<>();

  private EmojiSuggestions() {}

  /** The emoji for a finished word in this language, or null when none is clear. */
  static String forWord(String language, String word) {
    if (word == null) return null;
    String key = normalize(word);
    if (key.isEmpty()) return null;
    return map(language).get(key);
  }

  static int size(String language) {
    return map(language).size();
  }

  private static Map<String, String> map(String language) {
    String lang =
        language == null ? "en" : language.split("[-_]")[0].toLowerCase(Locale.ROOT);
    if (!DATA.containsKey(lang)) lang = "en";
    return PARSED.computeIfAbsent(
        lang,
        key -> {
          Map<String, String> words = new HashMap<>();
          for (String pair : DATA.get(key).split(" ")) {
            int at = pair.indexOf('=');
            if (at > 0) words.put(normalize(pair.substring(0, at)), pair.substring(at + 1));
          }
          return words;
        });
  }

  /** Lowercase without accents or apostrophes; only plain words match. */
  static String normalize(String word) {
    String value =
        Normalizer.normalize(word.trim().toLowerCase(Locale.ROOT), Normalizer.Form.NFD)
            .replaceAll("\\p{M}", "")
            .replace("ß", "ss")
            .replace("ł", "l")
            .replace("ø", "o")
            .replace("đ", "d")
            .replace("'", "")
            .replace("’", "");
    for (int i = 0; i < value.length(); i++)
      if (!Character.isLetter(value.charAt(i)) && value.charAt(i) != '-') return "";
    return value;
  }
}
"""
write_new(JAVA / "EmojiSuggestions.java", EMOJI_SUGGESTIONS_JAVA)
write_new(
    ROOT / "ui-demo/app/src/test/java/hu/keyboard/proof/EmojiSuggestionsTest.java",
    r"""// SPDX-License-Identifier: GPL-3.0-only
package hu.keyboard.proof;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertNull;
import static org.junit.Assert.assertTrue;

import org.junit.Test;

public final class EmojiSuggestionsTest {
  @Test public void spanishWordsOfferTheirEmoji() {
    assertEquals("😊", EmojiSuggestions.forWord("es", "feliz"));
    assertEquals("❤️", EmojiSuggestions.forWord("es", "amor"));
    assertEquals("🎂", EmojiSuggestions.forWord("es", "cumpleaños"));
    assertEquals("🔥", EmojiSuggestions.forWord("es", "fuego"));
    assertEquals("🐶", EmojiSuggestions.forWord("es", "perro"));
    assertEquals("🙏", EmojiSuggestions.forWord("es", "gracias"));
  }

  @Test public void accentsAndCaseDoNotMatter() {
    assertEquals("☕", EmojiSuggestions.forWord("es", "cafe"));
    assertEquals("☕", EmojiSuggestions.forWord("es", "café"));
    assertEquals("☕", EmojiSuggestions.forWord("es", "CAFÉ"));
    assertEquals("❤️", EmojiSuggestions.forWord("es", "Corazon"));
    assertEquals("❤️", EmojiSuggestions.forWord("es", "corazón"));
  }

  @Test public void otherLanguagesAndUnknownWords() {
    assertEquals("❤️", EmojiSuggestions.forWord("en", "love"));
    assertEquals("🎂", EmojiSuggestions.forWord("en", "birthday"));
    assertEquals("☕", EmojiSuggestions.forWord("de", "Kaffee"));
    assertEquals("🎂", EmojiSuggestions.forWord("fr", "anniversaire"));
    assertEquals("💻", EmojiSuggestions.forWord("es", "ordenador"));
    assertNull(EmojiSuggestions.forWord("es", "xqzwkj"));
    assertNull(EmojiSuggestions.forWord("es", ""));
    assertNull(EmojiSuggestions.forWord("es", "hola123"));
    assertNull(EmojiSuggestions.forWord("es", null));
  }

  @Test public void mapsStayBounded() {
    assertTrue(EmojiSuggestions.size("es") >= 200);
    for (String language : new String[] {"en", "de", "fr", "it", "pt", "pl", "nl", "hu"})
      assertTrue(language, EmojiSuggestions.size(language) >= 60);
  }
}
""",
)

# View: one emoji slot, in the typing strip or beside next-word proposals.
edit(
    view,
    """    /** A next-word proposal was tapped; insert it with its space. */
    default void pickNextWord(String value) {}""",
    """    /** A next-word proposal was tapped; insert it with its space. */
    default void pickNextWord(String value) {}

    /** The suggested emoji was tapped; it replaces the word it was offered for. */
    default void pickEmoji(String value) {}""",
)
edit(
    view,
    """  public void showNextWords(List<String> values) {""",
    """  // Fork change 5: the emoji offered for the word in progress or just finished.
  private String emojiSuggestion;

  public void showEmojiSuggestion(String value) {
    emojiSuggestion = value;
    invalidate();
  }

  public void showNextWords(List<String> values) {""",
)
edit(
    view,
    """    nextWords = new String[3];
    nextStripLatched = false;""",
    """    nextWords = new String[3];
    emojiSuggestion = null;
    nextStripLatched = false;""",
)
edit(
    view,
    """    return new String[] {
      settings.current().quote(suggestions.typed()), middle, rest.isEmpty() ? null : rest.get(0)
    };""",
    """    // One slot for the emoji, keeping the typed word and its correction.
    return new String[] {
      settings.current().quote(suggestions.typed()),
      middle,
      emojiSuggestion != null ? emojiSuggestion : rest.isEmpty() ? null : rest.get(0)
    };""",
    marker="emojiSuggestion != null ? emojiSuggestion",
)
edit(
    view,
    """    if (nextWordMode()) {
      String value = stripSlots()[i];
      if (value != null) output.pickNextWord(value);
      return;
    }""",
    """    if (nextWordMode()) {
      String value = stripSlots()[i];
      if (value != null && value.equals(emojiSuggestion)) output.pickEmoji(value);
      else if (value != null) output.pickNextWord(value);
      return;
    }""",
)
edit(
    view,
    """    if (i == 0) output.pick(suggestions.typed());""",
    """    if (i == 2 && emojiSuggestion != null) output.pickEmoji(emojiSuggestion);
    else if (i == 0) output.pick(suggestions.typed());""",
    marker="output.pickEmoji(emojiSuggestion);",
)

# Service: compute the emoji under the same hard gates, merge it into the
# strip without covering the next-word proposals, and replace on tap.
edit(
    service,
    '                if ("next_word".equals(k) || "learn_words".equals(k)\n'
    '                    || "language".equals(k)) refreshStrip();',
    '                if ("next_word".equals(k) || "learn_words".equals(k)\n'
    '                    || "emoji_suggestions".equals(k) || "language".equals(k)) refreshStrip();',
)
edit_any(
    service,
    [
        (
            """    // A paste offer owns the strip; next words only fill it when it is free.
    List<String> next = preview == null ? nextWordSuggestions() : List.of();
    keyboard.showSuggestions(privateField ? CompositionSession.Suggestions.NONE : shown, preview);
    keyboard.showNextWords(next);
    stripHandler.removeCallbacks(releaseStrip);""",
            """    // A paste offer owns the strip; next words only fill it when it is free.
    List<String> next = preview == null ? nextWordSuggestions() : List.of();
    String emoji = preview == null ? emojiSuggestion() : null;
    if (emoji != null && shown.typed().isEmpty()) next = withEmojiSlot(next, emoji);
    keyboard.showSuggestions(privateField ? CompositionSession.Suggestions.NONE : shown, preview);
    keyboard.showEmojiSuggestion(emoji);
    keyboard.showNextWords(next);
    stripHandler.removeCallbacks(releaseStrip);""",
        ),
        (
            """    // A paste offer owns the strip; next words only fill it when it is free.
    List<String> next = preview == null ? nextWordSuggestions() : List.of();
    keyboard.showSuggestions(privateField ? CompositionSession.Suggestions.NONE : shown, preview);
    keyboard.showNextWords(next);
    applyHeight();""",
            """    // A paste offer owns the strip; next words only fill it when it is free.
    List<String> next = preview == null ? nextWordSuggestions() : List.of();
    String emoji = preview == null ? emojiSuggestion() : null;
    if (emoji != null && shown.typed().isEmpty()) next = withEmojiSlot(next, emoji);
    keyboard.showSuggestions(privateField ? CompositionSession.Suggestions.NONE : shown, preview);
    keyboard.showEmojiSuggestion(emoji);
    keyboard.showNextWords(next);
    applyHeight();""",
        ),
    ],
    marker="noteOfferedNextWords(next, emoji)",
)
edit(
    service,
    """      keyboard.showSuggestions(CompositionSession.Suggestions.NONE, null);
      keyboard.showNextWords(List.of());""",
    """      keyboard.showSuggestions(CompositionSession.Suggestions.NONE, null);
      keyboard.showEmojiSuggestion(null);
      keyboard.showNextWords(List.of());""",
)
edit(
    service,
    """  @Override
  public void pickNextWord(String value) {""",
    r"""  /**
   * Fork change 5: the emoji for the word being typed, or for the word just
   * finished before a space. Fixed maps only, so nothing is learned or
   * stored; still never in password, private or no-learning fields (Muse
   * included), email, URL, numeric, name/address, no-suggestions or emoji
   * search, and never while dictating.
   */
  private String emojiSuggestion() {
    EditorInfo info = getCurrentInputEditorInfo();
    if (!inputViewActive
        || searching
        || sensitive
        || info == null
        || privateEditor(info)
        || (dictation != null && dictation.active())
        || !stripEnabled()
        || !settings.enabled("emoji_suggestions", true)) return null;
    if ((info.inputType & InputType.TYPE_MASK_CLASS) != InputType.TYPE_CLASS_TEXT
        || (info.inputType & InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS) != 0) return null;
    int variation = info.inputType & InputType.TYPE_MASK_VARIATION;
    if (variation == InputType.TYPE_TEXT_VARIATION_EMAIL_ADDRESS
        || variation == InputType.TYPE_TEXT_VARIATION_WEB_EMAIL_ADDRESS
        || variation == InputType.TYPE_TEXT_VARIATION_URI
        || variation == InputType.TYPE_TEXT_VARIATION_PERSON_NAME
        || variation == InputType.TYPE_TEXT_VARIATION_POSTAL_ADDRESS) return null;
    if (!shown.typed().isEmpty())
      return EmojiSuggestions.forWord(settings.language(), shown.typed());
    InputConnection ic = getCurrentInputConnection();
    if (ic == null) return null;
    CharSequence selected = ic.getSelectedText(0);
    if (selected != null && selected.length() > 0) return null;
    CharSequence after = ic.getTextAfterCursor(1, 0);
    if (after != null && after.length() > 0 && Character.isLetterOrDigit(after.charAt(0)))
      return null;
    CharSequence before = ic.getTextBeforeCursor(64, 0);
    if (before == null || before.length() == 0) return null;
    String text = before.toString();
    // Only right after the word and its space, so a comma is never eaten.
    if (!Character.isWhitespace(text.charAt(text.length() - 1))) return null;
    String previous = NextWords.context(text);
    return previous == null || previous.isEmpty()
        ? null
        : EmojiSuggestions.forWord(settings.language(), previous);
  }

  /** At most one emoji slot beside the proposals; alone, it sits in the middle. */
  private List<String> withEmojiSlot(List<String> next, String emoji) {
    List<String> slots = new java.util.ArrayList<>(next);
    if (slots.isEmpty()) return java.util.Arrays.asList(null, emoji, null);
    if (slots.size() >= 3) slots.set(2, emoji);
    else slots.add(emoji);
    return slots;
  }

  @Override
  public void pickEmoji(String value) {
    endDictation();
    if (searching || sensitive || value == null || value.isEmpty()) return;
    // Re-check against the text as it stands, so a stale offer replaces nothing.
    if (!value.equals(emojiSuggestion())) {
      refreshStrip();
      return;
    }
    InputConnection ic = getCurrentInputConnection();
    if (ic == null) return;
    if (!shown.typed().isEmpty()) {
      // As iOS: the emoji takes the place of the word being typed, plus its space.
      composition.pick(value);
    } else {
      CharSequence before = ic.getTextBeforeCursor(64, 0);
      if (before == null) return;
      String text = before.toString();
      int end = text.length();
      while (end > 0 && Character.isWhitespace(text.charAt(end - 1))) end--;
      int start = end;
      while (start > 0
          && (Character.isLetter(text.charAt(start - 1)) || text.charAt(start - 1) == '-'))
        start--;
      if (start == end || !ic.deleteSurroundingText(text.length() - start, 0)) return;
      composition.finish();
      ic.commitText(value + " ", 1);
    }
    updateShift();
    refreshStrip();
  }

  @Override
  public void pickNextWord(String value) {""",
    marker="private String emojiSuggestion()",
)

# Setting between next-word and learning, on by default.
edit(
    settings,
    """    toggle(getString(R.string.next_word), "next_word", true);
    note(
        getString(R.string.next_word_note));
    toggle(getString(R.string.learn_words), "learn_words", true);""",
    """    toggle(getString(R.string.next_word), "next_word", true);
    note(
        getString(R.string.next_word_note));
    toggle(getString(R.string.emoji_suggestions), "emoji_suggestions", true);
    note(
        getString(R.string.emoji_suggestions_note));
    toggle(getString(R.string.learn_words), "learn_words", true);""",
)

EMOJI_LOCALES = {
    "values": {
        "emoji_suggestions": "Suggested emoji",
        "emoji_suggestions_note": "When a word has a clear emoji, like happy, love or birthday, one strip slot offers it and tapping it replaces the word, as on iOS. Fixed lists per language: nothing is learned or stored, and never in passwords, private fields, email or web addresses.",
    },
    "values-es": {
        "emoji_suggestions": "Emojis sugeridos",
        "emoji_suggestions_note": "Cuando una palabra tiene un emoji claro, como feliz, amor o cumpleaños, un hueco de la franja lo ofrece y al tocarlo sustituye la palabra, como en iOS. Listas fijas por idioma: no se aprende ni se guarda nada, y nunca en contraseñas, campos privados, correo ni direcciones web.",
    },
    "values-hu": {
        "emoji_suggestions": "Javasolt emojik",
        "emoji_suggestions_note": "Ha egy szónak egyértelmű emojija van, például boldog, szerelem vagy születésnap, a sáv egyik helye felajánlja, és koppintva lecseréli a szót, mint iOS-en. Rögzített listák nyelvenként: semmit nem tanul és nem tárol, és soha nem jelenik meg jelszavakban, privát mezőkben, e-mailben vagy webcímekben.",
    },
    "values-de": {
        "emoji_suggestions": "Emoji-Vorschläge",
        "emoji_suggestions_note": "Hat ein Wort ein klares Emoji, wie glücklich, Liebe oder Geburtstag, bietet ein Platz in der Leiste es an und ein Tipp ersetzt das Wort, wie auf iOS. Feste Listen je Sprache: Nichts wird gelernt oder gespeichert, und nie in Passwörtern, privaten Feldern, E-Mail- oder Webadressen.",
    },
    "values-fr": {
        "emoji_suggestions": "Emojis suggérés",
        "emoji_suggestions_note": "Quand un mot a un emoji évident, comme heureux, amour ou anniversaire, un emplacement de la barre le propose et le toucher remplace le mot, comme sur iOS. Listes fixes par langue : rien n’est appris ni stocké, et jamais dans les mots de passe, les champs privés, les e-mails ou les adresses web.",
    },
    "values-it": {
        "emoji_suggestions": "Emoji suggerite",
        "emoji_suggestions_note": "Quando una parola ha un’emoji chiara, come felice, amore o compleanno, uno spazio della barra la offre e toccarla sostituisce la parola, come su iOS. Liste fisse per lingua: nulla viene imparato o salvato, e mai in password, campi privati, e-mail o indirizzi web.",
    },
    "values-pt-rBR": {
        "emoji_suggestions": "Emojis sugeridos",
        "emoji_suggestions_note": "Quando uma palavra tem um emoji claro, como feliz, amor ou aniversário, um espaço da barra oferece-o e tocar nele substitui a palavra, como no iOS. Listas fixas por idioma: nada é aprendido nem guardado, e nunca em senhas, campos privados, e-mail ou endereços web.",
    },
    "values-pl": {
        "emoji_suggestions": "Sugerowane emoji",
        "emoji_suggestions_note": "Gdy słowo ma oczywiste emoji, jak szczęśliwy, miłość czy urodziny, jedno miejsce na pasku je proponuje, a dotknięcie zastępuje słowo, jak w iOS. Stałe listy dla każdego języka: nic nie jest uczone ani zapisywane, i nigdy w hasłach, polach prywatnych, e-mailach ani adresach internetowych.",
    },
    "values-nl": {
        "emoji_suggestions": "Voorgestelde emoji",
        "emoji_suggestions_note": "Als een woord een duidelijke emoji heeft, zoals gelukkig, liefde of verjaardag, biedt één plek in de balk die aan en vervangt een tik het woord, zoals op iOS. Vaste lijsten per taal: er wordt niets geleerd of opgeslagen, en nooit in wachtwoorden, privé-velden, e-mail- of webadressen.",
    },
}

for folder, values in EMOJI_LOCALES.items():
    path = MAIN / "res" / folder / "strings.xml"
    text = path.read_text(encoding="utf-8")
    additions = "".join(
        f'    <string name="{key}">"{values[key]}"</string>\n'
        for key in ("emoji_suggestions", "emoji_suggestions_note")
        if f'name="{key}"' not in text
    )
    if additions:
        if "</resources>" not in text:
            raise SystemExit(f"PATCH ANCHOR MISSING in {folder}/strings.xml: </resources>")
        path.write_text(text.replace("</resources>", additions + "</resources>", 1), encoding="utf-8")
        changed.append(str(path.relative_to(ROOT)))

edit(
    privacy,
    "or URL fields; nothing is sent or synced, and it can be deleted in settings |",
    "or URL fields; nothing is sent or synced, and it can be deleted in settings |\n"
    "| Suggested emoji (fork change) | Fixed word-to-emoji lists per language, locally; "
    "nothing is learned or stored, and never in password, private or no-learning, "
    "email or URL fields |",
)


# ---------------------------------------------------------------- change 6: dictation punctuation
# As iOS: the recognizer is asked to infer unspoken punctuation (periods,
# commas, question marks) from pauses and intonation, instead of the user
# saying "punto" or "coma" (those words are never converted). Android's
# formatting extra exists since API 33, this app's minimum; providers that
# do not support it simply ignore it. Locally, Spanish closing ? or ! from
# the recognizer gain their opening ¿ or ¡ when missing. Nothing else is
# rewritten: no forced final period, no doubled marks, links untouched.

DICTATION_PUNCTUATION_JAVA = r"""// SPDX-License-Identifier: GPL-3.0-only
package hu.keyboard.proof;

import java.util.Locale;

/**
 * Fork change 6: the small local half of automatic dictation punctuation.
 * The recognizer infers the marks; in Spanish this only adds a missing
 * opening ¿ or ¡ to a sentence the recognizer already closed with ? or !.
 * It never converts spoken words such as "punto" into marks, never adds a
 * final period, and leaves links and existing marks alone. Applied to each
 * fresh partial and to the final text, so a rewritten partial cannot
 * accumulate marks: formatting is idempotent.
 */
final class DictationPunctuation {
  private DictationPunctuation() {}

  static String format(String languageTag, String text) {
    if (text == null || text.isEmpty() || languageTag == null) return text;
    String language = languageTag.split("[-_]")[0].toLowerCase(Locale.ROOT);
    if (!"es".equals(language)) return text;
    if (text.indexOf('?') < 0 && text.indexOf('!') < 0) return text;

    StringBuilder out = new StringBuilder(text.length() + 4);
    int sentenceStart = 0;
    int i = 0;
    while (i < text.length()) {
      char c = text.charAt(i);
      boolean boundary = c == '\n' || c == '…' || c == '.' || c == '?' || c == '!';
      // A dot between digits is a decimal or a version, not a sentence end.
      if (c == '.' && i > 0 && i + 1 < text.length()
          && Character.isDigit(text.charAt(i - 1))
          && Character.isDigit(text.charAt(i + 1))) boundary = false;
      // A mark glued to what follows is inside a link or a word
      // ("example.com/a?b=1"), not the end of a sentence.
      if ((c == '.' || c == '?' || c == '!') && i + 1 < text.length()) {
        char next = text.charAt(i + 1);
        if (!Character.isWhitespace(next) && ".?!…\"'”’»)]".indexOf(next) < 0)
          boundary = false;
      }
      if (!boundary) {
        i++;
        continue;
      }
      // One terminal run ("...", "?!", "…") ends one sentence; closing
      // quotes and brackets after it belong to that sentence.
      int end = i + 1;
      if (c != '\n') {
        while (end < text.length() && ".?!…".indexOf(text.charAt(end)) >= 0) end++;
        while (end < text.length() && "\"'”’»)]".indexOf(text.charAt(end)) >= 0) end++;
      }
      appendSentence(out, text, sentenceStart, end, c);
      sentenceStart = end;
      i = end;
    }
    if (sentenceStart < text.length())
      appendSentence(out, text, sentenceStart, text.length(), '\0');
    return out.toString();
  }

  private static void appendSentence(
      StringBuilder out, String text, int start, int end, char terminal) {
    String sentence = text.substring(start, end);
    char opener = terminal == '?' ? '¿' : terminal == '!' ? '¡' : '\0';
    if (opener == '\0'
        || sentence.indexOf(opener) >= 0
        || sentence.contains("://")
        || sentence.toLowerCase(Locale.ROOT).contains("www.")) {
      out.append(sentence);
      return;
    }
    int at = 0;
    while (at < sentence.length()
        && (Character.isWhitespace(sentence.charAt(at))
            || "«“\"'([{—–-".indexOf(sentence.charAt(at)) >= 0)) at++;
    boolean hasLetter = false;
    for (int j = at; j < sentence.length(); j++)
      if (Character.isLetter(sentence.charAt(j))) {
        hasLetter = true;
        break;
      }
    if (!hasLetter) {
      out.append(sentence);
      return;
    }
    out.append(sentence, 0, at).append(opener).append(sentence.substring(at));
  }
}
"""
write_new(JAVA / "DictationPunctuation.java", DICTATION_PUNCTUATION_JAVA)
write_new(
    ROOT / "ui-demo/app/src/test/java/hu/keyboard/proof/DictationPunctuationTest.java",
    r"""// SPDX-License-Identifier: GPL-3.0-only
package hu.keyboard.proof;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertNull;

import org.junit.Test;

public final class DictationPunctuationTest {
  private static String es(String text) {
    return DictationPunctuation.format("es-ES", text);
  }

  @Test public void missingSpanishOpenersAreAdded() {
    assertEquals("¿Qué tal?", es("Qué tal?"));
    assertEquals("¡Vale!", es("Vale!"));
    assertEquals("Hola. ¿Qué tal? ¡Muy bien!", es("Hola. Qué tal? Muy bien!"));
    assertEquals("¿Vienes mañana?\n¡Claro!", es("Vienes mañana?\nClaro!"));
    assertEquals("«¿Qué tal?»", es("«Qué tal?»"));
  }

  @Test public void existingMarksAreNeverDoubled() {
    assertEquals("¿Qué tal?", es("¿Qué tal?"));
    assertEquals("¡Vale!", es("¡Vale!"));
    assertEquals("¿Qué tal?!", es("Qué tal?!"));
    assertEquals("¿Qué tal?", es(es("Qué tal?")));
  }

  @Test public void nothingElseIsRewritten() {
    assertEquals("hola coma qué tal", es("hola coma qué tal"));
    assertEquals("vale punto nos vemos", es("vale punto nos vemos"));
    assertEquals("Son las 3.30. ¿Vale?", es("Son las 3.30. Vale?"));
    assertEquals("Mira https://example.com/a?b=1", es("Mira https://example.com/a?b=1"));
    assertEquals("", es(""));
    assertNull(DictationPunctuation.format("es-ES", null));
    assertEquals("How are you?", DictationPunctuation.format("en-US", "How are you?"));
  }
}
""",
)

dictation = JAVA / "Dictation.java"
edit(
    dictation,
    """  private SpeechRecognizer recognizer;
  private boolean active;""",
    """  private SpeechRecognizer recognizer;
  private boolean active;
  // Fork change 6: automatic punctuation, decided when dictation starts.
  private boolean punctuation = true;
  private String languageTag;""",
)
edit(
    dictation,
    """    cancel();
    ComponentName component = service(context);""",
    """    cancel();
    punctuation = new KeyboardSettings(context).enabled("dictation_punctuation", true);
    languageTag = tag;
    ComponentName component = service(context);""",
)
edit(
    dictation,
    "    intent.putExtra(RecognizerIntent.EXTRA_MAX_RESULTS, 1);\n",
    """    // Fork change 6: ask the recognizer to infer unspoken punctuation from
    // pauses and intonation, as iOS does. The extra exists since API 33,
    // this app's minimum; a provider without formatting ignores it, and
    // the first hypothesis is then the plain text as before. With
    // formatting the list holds the formatted text first and the raw text
    // second, hence two results.
    intent.putExtra(RecognizerIntent.EXTRA_MAX_RESULTS, punctuation ? 2 : 1);
    if (punctuation)
      intent.putExtra(
          RecognizerIntent.EXTRA_ENABLE_FORMATTING,
          RecognizerIntent.FORMATTING_OPTIMIZE_QUALITY);
""",
)
edit(
    dictation,
    """  private static String first(Bundle results) {""",
    """  /** Spanish opening marks for recognizer-closed sentences; see the helper. */
  private String formatted(String text) {
    return punctuation ? DictationPunctuation.format(languageTag, text) : text;
  }

  private static String first(Bundle results) {""",
)
edit(
    dictation,
    """      String text = first(results);
      cancel();
      listener.done(text);""",
    """      String text = formatted(first(results));
      cancel();
      listener.done(text);""",
)
edit(
    dictation,
    "      if (current()) listener.partial(first(results));",
    "      if (current()) listener.partial(formatted(first(results)));",
)

# Setting in the dictation section, on by default.
edit(
    settings,
    """    toggle(getString(R.string.microphone_dictation), "dictation", true);
    row(
        getString(R.string.microphone_permission),""",
    """    toggle(getString(R.string.microphone_dictation), "dictation", true);
    toggle(getString(R.string.dictation_punctuation), "dictation_punctuation", true);
    note(
        getString(R.string.dictation_punctuation_note));
    row(
        getString(R.string.microphone_permission),""",
)

PUNCTUATION_LOCALES = {
    "values": {
        "dictation_punctuation": "Dictation punctuation",
        "dictation_punctuation_note": "Asks the recognizer to infer periods, commas and question marks from pauses and intonation, as on iOS, instead of saying them. It depends on this phone's recognizer: some ignore the request and return plain text. In Spanish, a missing opening ¿ or ¡ is added locally. Turning it off returns to plain dictation.",
    },
    "values-es": {
        "dictation_punctuation": "Puntuación al dictar",
        "dictation_punctuation_note": "Pide al reconocedor que intuya puntos, comas e interrogaciones por las pausas y la entonación, como en iOS, sin tener que decirlos. Depende del reconocedor de este móvil: algunos ignoran la petición y devuelven texto sin puntuar. Si falta la ¿ o la ¡ de apertura, se añade en el propio teclado. Apagarlo vuelve al dictado de antes.",
    },
    "values-hu": {
        "dictation_punctuation": "Írásjelek diktáláskor",
        "dictation_punctuation_note": "Megkéri a felismerőt, hogy a szünetekből és a hanglejtésből következtessen a pontokra, vesszőkre és kérdőjelekre, mint iOS-en, ahelyett hogy kimondanád őket. A telefon felismerőjétől függ: némelyik figyelmen kívül hagyja a kérést, és írásjelek nélküli szöveget ad. Kikapcsolva a diktálás a régi módon működik.",
    },
    "values-de": {
        "dictation_punctuation": "Satzzeichen beim Diktieren",
        "dictation_punctuation_note": "Bittet den Erkenner, Punkte, Kommas und Fragezeichen aus Pausen und Betonung zu schließen, wie auf iOS, statt sie auszusprechen. Es hängt vom Erkenner dieses Telefons ab: Manche ignorieren die Bitte und liefern Text ohne Satzzeichen. Ausgeschaltet diktiert es wie bisher.",
    },
    "values-fr": {
        "dictation_punctuation": "Ponctuation en dictée",
        "dictation_punctuation_note": "Demande au reconnaisseur de deviner points, virgules et points d’interrogation d’après les pauses et l’intonation, comme sur iOS, au lieu de les dire. Cela dépend du reconnaisseur de ce téléphone : certains ignorent la demande et rendent un texte sans ponctuation. Désactivé, la dictée redevient comme avant.",
    },
    "values-it": {
        "dictation_punctuation": "Punteggiatura nella dettatura",
        "dictation_punctuation_note": "Chiede al riconoscitore di intuire punti, virgole e punti interrogativi da pause e intonazione, come su iOS, invece di dirli. Dipende dal riconoscitore di questo telefono: alcuni ignorano la richiesta e restituiscono testo senza punteggiatura. Disattivandolo, la dettatura torna come prima.",
    },
    "values-pt-rBR": {
        "dictation_punctuation": "Pontuação ao ditar",
        "dictation_punctuation_note": "Pede ao reconhecedor que adivinhe pontos, vírgulas e pontos de interrogação pelas pausas e pela entoação, como no iOS, em vez de os dizeres. Depende do reconhecedor deste telemóvel: alguns ignoram o pedido e devolvem texto sem pontuação. Desligado, o ditado volta ao de antes.",
    },
    "values-pl": {
        "dictation_punctuation": "Interpunkcja w dyktowaniu",
        "dictation_punctuation_note": "Prosi rozpoznawacz, by zgadywał kropki, przecinki i znaki zapytania z pauz i intonacji, jak w iOS, zamiast je wypowiadać. Zależy to od rozpoznawacza tego telefonu: niektóre ignorują prośbę i zwracają tekst bez interpunkcji. Po wyłączeniu dyktowanie działa jak wcześniej.",
    },
    "values-nl": {
        "dictation_punctuation": "Leestekens bij dicteren",
        "dictation_punctuation_note": "Vraagt de herkenner om punten, komma’s en vraagtekens uit pauzes en intonatie af te leiden, zoals op iOS, in plaats van ze uit te spreken. Het hangt af van de herkenner van deze telefoon: sommige negeren het verzoek en geven tekst zonder leestekens. Uitgeschakeld dicteert het weer als voorheen.",
    },
}

for folder, values in PUNCTUATION_LOCALES.items():
    path = MAIN / "res" / folder / "strings.xml"
    text = path.read_text(encoding="utf-8")
    additions = "".join(
        f'    <string name="{key}">"{values[key]}"</string>\n'
        for key in ("dictation_punctuation", "dictation_punctuation_note")
        if f'name="{key}"' not in text
    )
    if additions:
        if "</resources>" not in text:
            raise SystemExit(f"PATCH ANCHOR MISSING in {folder}/strings.xml: </resources>")
        path.write_text(text.replace("</resources>", additions + "</resources>", 1), encoding="utf-8")
        changed.append(str(path.relative_to(ROOT)))

edit(
    privacy,
    "| Optional dictation | Installed speech-recognition provider, usually Google; audio may be uploaded after separate approval |",
    "| Optional dictation | Installed speech-recognition provider, usually Google; audio may be uploaded after separate approval. "
    "Automatic punctuation (fork change, on by default) asks that provider to format the recognized text; "
    "in Spanish a missing opening ¿ or ¡ is added locally. No audio or text is stored by this keyboard |",
)


# ---------------------------------------------------------------- change 7: hide after search
# Browsers and web pages keep focus in the search field after a search, so
# without this the keyboard stays open over the results. Search/Go actions
# hide it. So do single-line web fields (a web page's own search box, say)
# that declare no action: there the committed newline is what submits the
# search. Send (messages, keep typing), Next (forms), Done, multi-line
# fields and a plain return in ordinary text keep the upstream behaviour.

enter_key = JAVA / "EnterKey.java"
edit(
    enter_key,
    "import android.view.inputmethod.EditorInfo;\n",
    "import android.text.InputType;\nimport android.view.inputmethod.EditorInfo;\n",
    marker="import android.text.InputType;",
)
edit(
    enter_key,
    """      default:
        return false;
    }
  }
}
""",
    """      default:
        return false;
    }
  }

  /**
   * Fork change 7: true when the keyboard hides itself after Enter. Search
   * and Go actions do. A single-line web field (web edit text or URI, not
   * multi-line) with no declared action does too: its search box submits on
   * the committed newline, and the page keeps focus over the results. Send,
   * Next, Done and a plain return in ordinary text leave it open.
   */
  static boolean hidesAfter(int imeOptions, int inputType) {
    int action = imeOptions & EditorInfo.IME_MASK_ACTION;
    if (action == EditorInfo.IME_ACTION_SEND
        || action == EditorInfo.IME_ACTION_NEXT
        || action == EditorInfo.IME_ACTION_DONE) return false;
    boolean performsAction =
        (imeOptions & EditorInfo.IME_FLAG_NO_ENTER_ACTION) == 0
            && action != EditorInfo.IME_ACTION_NONE
            && action != EditorInfo.IME_ACTION_UNSPECIFIED;
    if (performsAction)
      return action == EditorInfo.IME_ACTION_SEARCH || action == EditorInfo.IME_ACTION_GO;
    if ((inputType & InputType.TYPE_MASK_CLASS) != InputType.TYPE_CLASS_TEXT
        || (inputType & InputType.TYPE_TEXT_FLAG_MULTI_LINE) != 0) return false;
    int variation = inputType & InputType.TYPE_MASK_VARIATION;
    return variation == InputType.TYPE_TEXT_VARIATION_WEB_EDIT_TEXT
        || variation == InputType.TYPE_TEXT_VARIATION_URI;
  }
}
""",
    marker="hidesAfter",
)

edit(
    service,
    """      ic.performEditorAction(action);
    } else ic.commitText("\\n", 1);""",
    """      ic.performEditorAction(action);
    } else ic.commitText("\\n", 1);
    // Fork change 7: close over the results after a search; the editor (a
    // browser bar or a web page's search box) keeps focus, so the keyboard
    // would stay open otherwise. Send/Next/Done never reach this as true.
    if (EnterKey.hidesAfter(info.imeOptions, info.inputType)) requestHideSelf(0);""",
    marker="EnterKey.hidesAfter(info.imeOptions, info.inputType)",
)

enter_test = ROOT / "ui-demo/app/src/test/java/hu/keyboard/proof/EnterKeyTest.java"
edit(
    enter_test,
    "import android.view.inputmethod.EditorInfo;\n",
    "import android.text.InputType;\nimport android.view.inputmethod.EditorInfo;\n",
    marker="import android.text.InputType;",
)
edit(
    enter_test,
    """  @Test public void emojiSearchUsesThePrimaryKey() {
    assertTrue(EnterKey.primary(EditorInfo.IME_ACTION_UNSPECIFIED, true));
  }
}
""",
    """  @Test public void emojiSearchUsesThePrimaryKey() {
    assertTrue(EnterKey.primary(EditorInfo.IME_ACTION_UNSPECIFIED, true));
  }

  private static final int WEB =
      InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_WEB_EDIT_TEXT;
  private static final int URI =
      InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_URI;
  private static final int TEXT = InputType.TYPE_CLASS_TEXT;

  @Test public void searchAndGoHideTheKeyboard() {
    assertTrue(EnterKey.hidesAfter(EditorInfo.IME_ACTION_SEARCH, TEXT));
    assertTrue(EnterKey.hidesAfter(EditorInfo.IME_ACTION_GO, TEXT));
  }

  @Test public void singleLineWebFieldsHideTheKeyboard() {
    // A web page's own search box declares no action; the newline submits.
    assertTrue(EnterKey.hidesAfter(EditorInfo.IME_ACTION_UNSPECIFIED, WEB));
    assertTrue(EnterKey.hidesAfter(EditorInfo.IME_ACTION_NONE, WEB));
    assertTrue(
        EnterKey.hidesAfter(
            EditorInfo.IME_ACTION_SEARCH | EditorInfo.IME_FLAG_NO_ENTER_ACTION, WEB));
    assertTrue(EnterKey.hidesAfter(EditorInfo.IME_ACTION_UNSPECIFIED, URI));
  }

  @Test public void otherEntersKeepTheKeyboardOpen() {
    assertFalse(EnterKey.hidesAfter(EditorInfo.IME_ACTION_SEND, TEXT));
    assertFalse(EnterKey.hidesAfter(EditorInfo.IME_ACTION_NEXT, TEXT));
    assertFalse(EnterKey.hidesAfter(EditorInfo.IME_ACTION_DONE, TEXT));
    assertFalse(EnterKey.hidesAfter(EditorInfo.IME_ACTION_SEND, WEB));
    assertFalse(EnterKey.hidesAfter(EditorInfo.IME_ACTION_NEXT, WEB));
    assertFalse(EnterKey.hidesAfter(EditorInfo.IME_ACTION_DONE, WEB));
    assertFalse(EnterKey.hidesAfter(EditorInfo.IME_ACTION_UNSPECIFIED, TEXT));
    assertFalse(EnterKey.hidesAfter(EditorInfo.IME_ACTION_NONE, TEXT));
    assertFalse(
        EnterKey.hidesAfter(
            EditorInfo.IME_ACTION_UNSPECIFIED, WEB | InputType.TYPE_TEXT_FLAG_MULTI_LINE));
    assertFalse(
        EnterKey.hidesAfter(
            EditorInfo.IME_ACTION_SEARCH | EditorInfo.IME_FLAG_NO_ENTER_ACTION, TEXT));
  }
}
""",
    marker="searchAndGoHideTheKeyboard",
)


# ---------------------------------------------------------------- change 8: better predictions
# Two-word context, recency, tapped/ignored proposals and repeated personal
# words, all inside the change-4 store and its hard privacy gate. The old
# pair store migrates in LearnedWords.parse; the settings row still deletes
# the same "pairs" key, so it deletes everything learned here too.

edit(
    service,
    '  private String lastLearnedKey = "";\n',
    """  private String lastLearnedKey = "";
  // Fork change 8: proposals on show, so a tap can rise and a pass-over can sink.
  private List<String> offeredNext = List.of();
  private String offeredPrevTwo, offeredPrev, offeredLanguage;
  // Proposals already on show for the next context while the previous set is
  // still unresolved (the strip refreshes before the finished word is learned).
  private List<String> pendingNext = List.of();
  private String pendingPrevTwo, pendingPrev, pendingLanguage;
  private String lastNextPrevTwo, lastNextPrev, lastNextLanguage;
""",
    marker="private List<String> offeredNext",
)

# Personal completions join the typing strip without covering the correction;
# note what next-word proposals are actually on show (emoji slot excluded).
edit(
    service,
    """    if (emoji != null && shown.typed().isEmpty()) next = withEmojiSlot(next, emoji);
    keyboard.showSuggestions(privateField ? CompositionSession.Suggestions.NONE : shown, preview);""",
    """    if (emoji != null && shown.typed().isEmpty()) next = withEmojiSlot(next, emoji);
    noteOfferedNextWords(next, emoji);
    keyboard.showSuggestions(displaySuggestions(privateField), preview);""",
    marker="noteOfferedNextWords(next, emoji)",
)

# Proposals now read the two finished words before the cursor.
edit(
    service,
    '      return nextWords("", capitalsAtCursor());',
    '      return nextWords(new String[] {"", ""}, "", capitalsAtCursor());',
)
edit(
    service,
    """    String previous = NextWords.context(beforeText.toString());
    if (previous == null) return List.of();
    return nextWords(previous, previous.isEmpty() && capitalsAtCursor());""",
    """    String previous = NextWords.context(beforeText.toString());
    if (previous == null) return List.of();
    // Null learned context is code-like text: fixed proposals only there.
    String[] context = LearnedWords.contextWords(beforeText.toString());
    return nextWords(context, previous, previous.isEmpty() && capitalsAtCursor());""",
    marker="LearnedWords.contextWords(beforeText.toString())",
)

edit(
    service,
    """  /** Fixed proposals, with this phone's learned pairs first when allowed here. */
  private List<String> nextWords(String previous, boolean capitalize) {
    List<String> fixed = NextWords.suggest(settings.language(), previous, capitalize);
    if (!learningAllowed()) return fixed;
    return learnedWords().suggest(settings.language(), previous, capitalize, fixed);
  }""",
    """  /** Fixed proposals, with this phone's learned suggestions first when allowed here. */
  private List<String> nextWords(String[] context, String previous, boolean capitalize) {
    lastNextPrevTwo = context == null ? null : context[0];
    lastNextPrev = context == null ? previous : context[1];
    lastNextLanguage = settings.language();
    List<String> fixed = NextWords.suggest(settings.language(), previous, capitalize);
    if (!learningAllowed() || context == null) return fixed;
    return learnedWords()
        .suggest(settings.language(), context[0], context[1], capitalize, fixed, today());
  }

  private static int today() {
    return (int) (System.currentTimeMillis() / 86_400_000L);
  }

  /**
   * Typing suggestions plus repeated personal words from this phone, in the
   * other slots only: the typed word, its correction and the emoji slot keep
   * their places, and nothing personal shows where learning is not allowed.
   */
  private CompositionSession.Suggestions displaySuggestions(boolean privateField) {
    if (privateField) return CompositionSession.Suggestions.NONE;
    if (shown.typed().isEmpty() || !learningAllowed()) return shown;
    List<String> personal =
        learnedWords().completions(settings.language(), shown.typed(), today());
    if (personal.isEmpty()) return shown;
    List<String> others = new java.util.ArrayList<>(personal);
    for (String other : shown.others()) {
      if (others.size() >= 2) break;
      boolean seen = other.equalsIgnoreCase(shown.typed())
          || (shown.correction() != null && other.equalsIgnoreCase(shown.correction()));
      for (String existing : others) seen |= existing.equalsIgnoreCase(other);
      if (!seen) others.add(other);
    }
    return new CompositionSession.Suggestions(
        shown.typed(), shown.correction(), List.copyOf(others.subList(0, Math.min(2, others.size()))));
  }

  /** Remembers the next-word proposals actually on show, for tap/ignore learning. */
  private void noteOfferedNextWords(List<String> displayed, String emoji) {
    List<String> words = new java.util.ArrayList<>();
    for (String word : displayed)
      if (word != null && !word.equals(emoji)) words.add(word);
    if (words.isEmpty()) return; // Typing or a paste offer hides them; not a pass-over yet.
    if (words.equals(offeredNext)
        && same(lastNextPrevTwo, offeredPrevTwo)
        && same(lastNextPrev, offeredPrev)
        && same(lastNextLanguage, offeredLanguage)) return;
    if (words.equals(pendingNext)
        && same(lastNextPrevTwo, pendingPrevTwo)
        && same(lastNextPrev, pendingPrev)
        && same(lastNextLanguage, pendingLanguage)) return;
    if (!offeredNext.isEmpty()
        && !(same(lastNextPrevTwo, offeredPrevTwo)
            && same(lastNextPrev, offeredPrev)
            && same(lastNextLanguage, offeredLanguage))) {
      pendingNext = List.copyOf(words);
      pendingPrevTwo = lastNextPrevTwo;
      pendingPrev = lastNextPrev;
      pendingLanguage = lastNextLanguage;
      return;
    }
    offeredNext = List.copyOf(words);
    offeredPrevTwo = lastNextPrevTwo;
    offeredPrev = lastNextPrev;
    offeredLanguage = lastNextLanguage;
    pendingNext = List.of();
  }

  private static boolean same(String a, String b) {
    return a == null ? b == null : a.equals(b);
  }

  /**
   * The user finished a word while proposals were on show: the ones not
   * chosen were passed over. Only counts when the finished word's context is
   * the offered context, in a field where learning is allowed.
   */
  private boolean resolveOfferedNextWords(String[] triple) {
    if (offeredNext.isEmpty() && pendingNext.isEmpty()) return false;
    List<String> offered = offeredNext;
    List<String> pending = pendingNext;
    offeredNext = List.of();
    pendingNext = List.of();
    if (triple == null || !learningAllowed()) return false;
    String chosen = LearnedWords.normalize(triple[2]);
    boolean changed =
        ignorePassedOver(offered, offeredPrevTwo, offeredPrev, offeredLanguage, triple, chosen);
    boolean sameContext =
        same(pendingPrevTwo, offeredPrevTwo)
            && same(pendingPrev, offeredPrev)
            && same(pendingLanguage, offeredLanguage);
    if (!sameContext)
      changed |=
          ignorePassedOver(pending, pendingPrevTwo, pendingPrev, pendingLanguage, triple, chosen);
    // Proposals for after the word just finished become the set on show.
    if (!pending.isEmpty()
        && settings.language().equals(pendingLanguage)
        && same(pendingPrev, chosen)
        && same(pendingPrevTwo, triple[1])) {
      offeredNext = pending;
      offeredPrevTwo = pendingPrevTwo;
      offeredPrev = pendingPrev;
      offeredLanguage = pendingLanguage;
    }
    return changed;
  }

  private boolean ignorePassedOver(
      List<String> offered,
      String prevTwo,
      String prev,
      String language,
      String[] triple,
      String chosen) {
    if (offered.isEmpty()
        || !settings.language().equals(language)
        || !same(triple[0], prevTwo)
        || !same(triple[1], prev)) return false;
    boolean changed = false;
    for (String word : offered)
      if (!word.equalsIgnoreCase(chosen))
        changed |= learnedWords().ignore(language, prevTwo, prev, word, today());
    return changed;
  }""",
    marker="private CompositionSession.Suggestions displaySuggestions",
)

# The field gate itself now lives in LearnedWords, where it is unit-tested.
edit(
    service,
    """    if ((info.inputType & InputType.TYPE_MASK_CLASS) != InputType.TYPE_CLASS_TEXT
        || (info.inputType & InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS) != 0) return false;
    int variation = info.inputType & InputType.TYPE_MASK_VARIATION;
    return variation != InputType.TYPE_TEXT_VARIATION_EMAIL_ADDRESS
        && variation != InputType.TYPE_TEXT_VARIATION_WEB_EMAIL_ADDRESS
        && variation != InputType.TYPE_TEXT_VARIATION_URI
        && variation != InputType.TYPE_TEXT_VARIATION_PERSON_NAME
        && variation != InputType.TYPE_TEXT_VARIATION_POSTAL_ADDRESS;
  }

  private LearnedWords learnedWords() {""",
    """    return LearnedWords.allowedField(info.inputType, info.imeOptions);
  }

  private LearnedWords learnedWords() {""",
    marker="LearnedWords.allowedField(info.inputType, info.imeOptions)",
)

# Learning a finished word now counts its two-word context and personal word,
# and resolves any proposals that were on show for that context.
edit(
    service,
    """  /** Counts the pair just finished at the cursor, once per position. */
  private void learnFromCursor() {
    if (!learningAllowed()) return;
    InputConnection ic = getCurrentInputConnection();
    if (ic == null) return;
    CharSequence before = ic.getTextBeforeCursor(160, 0);
    String[] pair = LearnedWords.lastPair(before == null ? null : before.toString());
    if (pair == null) return;
    SurroundingText text = ic.getSurroundingText(0, 0, 0);
    int cursor =
        text == null || text.getOffset() < 0 ? -1 : text.getOffset() + text.getSelectionEnd();
    String key = cursor + "|" + settings.language() + "|" + pair[0] + "|" + pair[1];
    if (key.equals(lastLearnedKey)) return;
    lastLearnedKey = key;
    if (learnedWords().learn(settings.language(), pair[0], pair[1])) saveLearned();
  }""",
    """  /** Counts the word just finished at the cursor, once per position. */
  private void learnFromCursor() {
    if (!learningAllowed()) return;
    InputConnection ic = getCurrentInputConnection();
    if (ic == null) return;
    CharSequence before = ic.getTextBeforeCursor(160, 0);
    String[] triple = LearnedWords.lastWords(before == null ? null : before.toString());
    if (triple == null) {
      offeredNext = List.of();
      pendingNext = List.of();
      return;
    }
    boolean changed = resolveOfferedNextWords(triple);
    SurroundingText text = ic.getSurroundingText(0, 0, 0);
    int cursor =
        text == null || text.getOffset() < 0 ? -1 : text.getOffset() + text.getSelectionEnd();
    String key =
        cursor + "|" + settings.language() + "|" + triple[0] + "|" + triple[1] + "|" + triple[2];
    if (key.equals(lastLearnedKey)) {
      if (changed) saveLearned();
      return;
    }
    lastLearnedKey = key;
    changed |=
        learnedWords()
            .learnContext(settings.language(), triple[0], triple[1], triple[2], today());
    if (changed) saveLearned();
  }""",
    marker="String[] triple = LearnedWords.lastWords",
)

# Tapping a next-word proposal reinforces it in its context; tapping a
# completion reinforces that personal word.
edit(
    service,
    """    composition.finish();
    CharSequence before = ic.getTextBeforeCursor(1, 0);
    String prefix = "";
    if (before != null && before.length() > 0) {
      char last = before.charAt(before.length() - 1);
      if (!Character.isWhitespace(last) && last != '¿' && last != '¡' && last != '('
          && last != '«' && last != '"') prefix = " ";
    }
    ic.commitText(prefix + value + " ", 1);
    learnFromCursor();""",
    """    composition.finish();
    CharSequence tapBefore = ic.getTextBeforeCursor(128, 0);
    String[] tapContext =
        offeredNext.isEmpty()
            ? LearnedWords.contextWords(tapBefore == null ? "" : tapBefore.toString())
            : new String[] {offeredPrevTwo, offeredPrev};
    String tapLanguage = settings.language();
    CharSequence before = ic.getTextBeforeCursor(1, 0);
    String prefix = "";
    if (before != null && before.length() > 0) {
      char last = before.charAt(before.length() - 1);
      if (!Character.isWhitespace(last) && last != '¿' && last != '¡' && last != '('
          && last != '«' && last != '"') prefix = " ";
    }
    ic.commitText(prefix + value + " ", 1);
    learnFromCursor();
    if (learningAllowed()
        && tapContext != null
        && learnedWords().tap(tapLanguage, tapContext[0], tapContext[1], value, today()))
      saveLearned();""",
    marker="String[] tapContext",
)
edit(
    service,
    """    if (value != null) {
      composition.pick(value);
      learnFromCursor();
      return;
    }""",
    """    if (value != null) {
      composition.pick(value);
      learnFromCursor();
      if (learningAllowed() && learnedWords().tapWord(settings.language(), value, today()))
        saveLearned();
      return;
    }""",
    marker="learnedWords().tapWord(settings.language(), value, today())",
)
edit(
    service,
    'learnedWords().learnText(settings.language(), value)',
    'learnedWords().learnText(settings.language(), value, today())',
)

# Privacy doc: say what change 8 counts, still only on this phone.
edit(
    privacy,
    "optional on-device learning (on by default) counts word pairs in private app storage",
    "optional on-device learning (on by default) counts word pairs, two-word contexts, "
    "repeated words and tapped or ignored suggestions in private app storage",
    marker="two-word contexts",
)
edit(
    privacy,
    "Apart from the optional learned word-pair counts described above",
    "Apart from the optional learned word counts described above",
    marker="optional learned word counts",
)
edit(
    privacy,
    "Learned word-pair counts, when learning is enabled",
    "Learned word counts, when learning is enabled",
    marker="Learned word counts, when",
)

# ---------------------------------------------------------------- change 9: search magnifier
# Jonás asked for the iPhone search key: the same blue key, but a white
# magnifying glass where the localized "Search" label was. Only the drawing
# changes; the label stays in enterLabel, and Go, Send, Done, Next and a
# plain return keep their existing labels and behaviour (change 7 included).

edit(
    enter_key,
    """  /**
   * Fork change 7: true when the keyboard hides itself after Enter.""",
    """  /**
   * Fork change 9: true when the blue return key draws a magnifying glass
   * instead of its label. That is the Search action, and the keyboard's own
   * emoji search, whose key is already the primary Search key. Go, Send,
   * Done, Next and a plain return keep their labels.
   */
  static boolean searchIcon(int imeOptions, boolean searching) {
    if (searching) return true;
    if ((imeOptions & EditorInfo.IME_FLAG_NO_ENTER_ACTION) != 0) return false;
    return (imeOptions & EditorInfo.IME_MASK_ACTION) == EditorInfo.IME_ACTION_SEARCH;
  }

  /**
   * Fork change 7: true when the keyboard hides itself after Enter.""",
    marker="searchIcon",
)

edit(
    view,
    """  // Search, Go, Send and Done draw as a blue key with a white label, as on iOS.
  private boolean primaryEnter;""",
    """  // Search, Go, Send and Done draw as a blue key with a white label, as on iOS.
  private boolean primaryEnter;
  // Fork change 9: Search draws a white magnifying glass instead of its label.
  private boolean searchEnter;

  public void setSearchEnter(boolean value) {
    if (searchEnter == value) return;
    searchEnter = value;
    invalidate();
  }""",
    marker="private boolean searchEnter;",
)
edit(
    view,
    "    enterLabel = action;\n",
    "    enterLabel = action;\n    searchEnter = false;\n",
    marker="searchEnter = false;",
)
edit(
    view,
    """          if (imeMode && !enterLabel.isEmpty()) {
            // 0xfffffffe: pure white on the blue key, outside the dark-theme colour mapping.
            fill(blueEnter(k) ? 0xfffffffe : Color.BLACK);
            paint.setTypeface(font);
            paint.setTextSize(36);
            paint.setTextAlign(Paint.Align.CENTER);
            c.drawText(enterLabel, 0, 12, paint);
            break;
          }""",
    """          if (imeMode && !enterLabel.isEmpty()) {
            // 0xfffffffe: pure white on the blue key, outside the dark-theme colour mapping.
            fill(blueEnter(k) ? 0xfffffffe : Color.BLACK);
            if (searchEnter && blueEnter(k)) {
              // Fork change 9: the iPhone magnifying glass, drawn rather than
              // typeset so no emoji font is involved. enterLabel still holds
              // the localized "Search" wording.
              paint.setStyle(Paint.Style.STROKE);
              paint.setStrokeWidth(6.5f);
              paint.setStrokeCap(Paint.Cap.ROUND);
              paint.setStrokeJoin(Paint.Join.ROUND);
              c.drawCircle(-10, -10, 31, paint);
              c.drawLine(13, 13, 35, 35, paint);
            } else {
              paint.setTypeface(font);
              paint.setTextSize(36);
              paint.setTextAlign(Paint.Align.CENTER);
              c.drawText(enterLabel, 0, 12, paint);
            }
            break;
          }""",
    marker="Fork change 9: the iPhone magnifying glass",
)

edit(
    service,
    """      keyboard.setPasswordEditor(info != null && isSensitive(info));
      refreshStrip();""",
    """      keyboard.setPasswordEditor(info != null && isSensitive(info));
      refreshStrip();
      keyboard.setSearchEnter(
          EnterKey.searchIcon(info == null ? 0 : info.imeOptions, searching));""",
    marker="keyboard.setSearchEnter(",
)

edit(
    enter_test,
    "  private static final int WEB =\n",
    """  @Test public void searchDrawsTheMagnifyingGlass() {
    assertTrue(EnterKey.searchIcon(EditorInfo.IME_ACTION_SEARCH, false));
    assertTrue(EnterKey.searchIcon(EditorInfo.IME_ACTION_UNSPECIFIED, true));
  }

  @Test public void otherEntersKeepTheirLabels() {
    assertFalse(EnterKey.searchIcon(EditorInfo.IME_ACTION_GO, false));
    assertFalse(EnterKey.searchIcon(EditorInfo.IME_ACTION_SEND, false));
    assertFalse(EnterKey.searchIcon(EditorInfo.IME_ACTION_DONE, false));
    assertFalse(EnterKey.searchIcon(EditorInfo.IME_ACTION_NEXT, false));
    assertFalse(EnterKey.searchIcon(EditorInfo.IME_ACTION_UNSPECIFIED, false));
    assertFalse(EnterKey.searchIcon(EditorInfo.IME_ACTION_NONE, false));
    assertFalse(
        EnterKey.searchIcon(
            EditorInfo.IME_ACTION_SEARCH | EditorInfo.IME_FLAG_NO_ENTER_ACTION, false));
  }

  private static final int WEB =
""",
    marker="searchDrawsTheMagnifyingGlass",
)

# ---------------------------------------------------------------- change 10: Go arrow and web dot
# Jonás asked for the iPhone browser row: the blue Go key carries a white
# right arrow instead of its label, and a "." key sits between the space bar
# and that blue key. The dot is only for single-line web/URL fields (a
# browser address bar); ordinary text, email and password rows are untouched
# (email/password already split the space bar for "@" and "." upstream).
# Search keeps its magnifying glass; Send, Done, Next and a plain return
# keep their labels. enterLabel still holds the localized "Go" wording.

edit(
    enter_key,
    """  /**
   * Fork change 7: true when the keyboard hides itself after Enter.""",
    """  /**
   * Fork change 10: true when the blue return key draws a right arrow
   * instead of its label. That is only the Go action; Search keeps its
   * magnifying glass and Send, Done, Next and a plain return keep labels.
   */
  static boolean goIcon(int imeOptions) {
    if ((imeOptions & EditorInfo.IME_FLAG_NO_ENTER_ACTION) != 0) return false;
    return (imeOptions & EditorInfo.IME_MASK_ACTION) == EditorInfo.IME_ACTION_GO;
  }

  /**
   * Fork change 10 geometry, in the board's 1179-unit coordinates: the web
   * row's blue key is about 15.5% of the board, as in the current iOS
   * address bar, instead of the upstream return key's 22.5%. The space bar
   * takes the width the blue key gives up; the dot keeps its 118-unit width
   * and the usual 16-unit gaps. Search and Go share this row geometry, so
   * the blue key does not change width between them.
   */
  static final float WEB_SPACE_RIGHT = 828;
  static final float WEB_DOT_LEFT = 844;
  static final float WEB_DOT_RIGHT = 962;
  static final float WEB_BLUE_LEFT = 978;
  // Go arrow stroke, same board coordinates: as thin as the iOS original.
  static final float GO_ARROW_STROKE = 5.5f;

  /**
   * Fork change 10: true when a "." key sits between the space bar and the
   * blue key, as in Safari's address bar. Only single-line web fields: URI
   * and web edit text. Ordinary text, email, passwords and multi-line web
   * text keep the upstream bottom row.
   */
  static boolean webDot(int inputType) {
    if ((inputType & InputType.TYPE_MASK_CLASS) != InputType.TYPE_CLASS_TEXT
        || (inputType & InputType.TYPE_TEXT_FLAG_MULTI_LINE) != 0) return false;
    int variation = inputType & InputType.TYPE_MASK_VARIATION;
    return variation == InputType.TYPE_TEXT_VARIATION_URI
        || variation == InputType.TYPE_TEXT_VARIATION_WEB_EDIT_TEXT;
  }

  /**
   * Fork change 7: true when the keyboard hides itself after Enter.""",
    marker="goIcon",
)

edit(
    view,
    """  public void setSearchEnter(boolean value) {
    if (searchEnter == value) return;
    searchEnter = value;
    invalidate();
  }""",
    """  public void setSearchEnter(boolean value) {
    if (searchEnter == value) return;
    searchEnter = value;
    invalidate();
  }

  // Fork change 10: Go draws a white right arrow instead of its label, and
  // web fields get a "." key between the space bar and the blue key.
  private boolean goEnter, webDotKey;

  public void setGoEnter(boolean value) {
    if (goEnter == value) return;
    goEnter = value;
    invalidate();
  }

  public void setWebDotKey(boolean value) {
    if (webDotKey == value) return;
    webDotKey = value;
    invalidate();
  }""",
    marker="private boolean goEnter, webDotKey;",
)
edit(
    view,
    "    searchEnter = false;\n",
    "    searchEnter = false;\n    goEnter = false;\n",
    marker="goEnter = false;",
)
edit(
    view,
    '    String layout = settings.layout(), wanted = language.code() + layout + addressKeys;\n',
    '    String layout = settings.layout(), wanted = language.code() + layout + addressKeys + webDotKey;\n',
    marker="+ webDotKey;",
)
edit(
    view,
    """        result.add(new Key(".", new RectF(r.right - 118, r.top, r.right, r.bottom)));
        continue;
      }""",
    """        result.add(new Key(".", new RectF(r.right - 118, r.top, r.right, r.bottom)));
        continue;
      }
      if (webDotKey && k.label.equals("space")) {
        // Fork change 10: Safari's address-bar row. "." sits between the
        // space bar and a narrower blue key; the space bar takes the width
        // the blue key gives up. Drawing and hit testing share these bounds.
        RectF r = k.rect;
        result.add(new Key("space", new RectF(r.left, r.top, EnterKey.WEB_SPACE_RIGHT, r.bottom)));
        result.add(
            new Key(".", new RectF(EnterKey.WEB_DOT_LEFT, r.top, EnterKey.WEB_DOT_RIGHT, r.bottom)));
        continue;
      }
      if (webDotKey && k.label.equals("return")) {
        // Fork change 10: the blue Go/Search key at the reference width.
        RectF r = k.rect;
        result.add(new Key("return", new RectF(EnterKey.WEB_BLUE_LEFT, r.top, r.right, r.bottom)));
        continue;
      }""",
    marker="Fork change 10: Safari's address-bar row",
)
edit(
    view,
    """              c.drawCircle(-10, -10, 31, paint);
              c.drawLine(13, 13, 35, 35, paint);
            } else {""",
    """              c.drawCircle(-10, -10, 31, paint);
              c.drawLine(13, 13, 35, 35, paint);
            } else if (goEnter && blueEnter(k)) {
              // Fork change 10: the iPhone right arrow, drawn rather than
              // typeset. enterLabel still holds the localized "Go" wording.
              paint.setStyle(Paint.Style.STROKE);
              paint.setStrokeWidth(EnterKey.GO_ARROW_STROKE);
              paint.setStrokeCap(Paint.Cap.ROUND);
              paint.setStrokeJoin(Paint.Join.ROUND);
              c.drawLine(-24, 0, 24, 0, paint);
              c.drawLine(6, -18, 24, 0, paint);
              c.drawLine(6, 18, 24, 0, paint);
            } else {""",
    marker="Fork change 10: the iPhone right arrow",
)

edit(
    service,
    """      keyboard.setSearchEnter(
          EnterKey.searchIcon(info == null ? 0 : info.imeOptions, searching));""",
    """      keyboard.setSearchEnter(
          EnterKey.searchIcon(info == null ? 0 : info.imeOptions, searching));
      keyboard.setGoEnter(EnterKey.goIcon(info == null ? 0 : info.imeOptions));
      keyboard.setWebDotKey(
          !searching && info != null && EnterKey.webDot(info.inputType));""",
    marker="keyboard.setGoEnter(",
)
edit(
    service,
    "      keyboard.setFieldLayout(false, false);\n",
    "      keyboard.setFieldLayout(false, false);\n      keyboard.setWebDotKey(false);\n",
    marker="keyboard.setWebDotKey(false);",
)

edit(
    enter_test,
    "  private static final int WEB =\n",
    """  @Test public void goDrawsTheRightArrow() {
    assertTrue(EnterKey.goIcon(EditorInfo.IME_ACTION_GO));
    assertFalse(EnterKey.goIcon(EditorInfo.IME_ACTION_SEARCH));
    assertFalse(EnterKey.goIcon(EditorInfo.IME_ACTION_SEND));
    assertFalse(EnterKey.goIcon(EditorInfo.IME_ACTION_DONE));
    assertFalse(EnterKey.goIcon(EditorInfo.IME_ACTION_NEXT));
    assertFalse(EnterKey.goIcon(EditorInfo.IME_ACTION_UNSPECIFIED));
    assertFalse(EnterKey.goIcon(EditorInfo.IME_ACTION_NONE));
    assertFalse(
        EnterKey.goIcon(EditorInfo.IME_ACTION_GO | EditorInfo.IME_FLAG_NO_ENTER_ACTION));
    // Stroke as thin as the iOS original, length unchanged.
    assertTrue(EnterKey.GO_ARROW_STROKE >= 5 && EnterKey.GO_ARROW_STROKE <= 6);
  }

  @Test public void webFieldsGetTheDotKey() {
    assertTrue(EnterKey.webDot(URI));
    assertTrue(EnterKey.webDot(WEB));
  }

  @Test public void webBlueKeyMatchesTheReferenceWidth() {
    // Board coordinates: 1179 wide, blue key ending at 1161, space from 300.
    float blue = 1161 - EnterKey.WEB_BLUE_LEFT;
    assertTrue(blue / 1179 >= 0.15f && blue / 1179 <= 0.16f);
    assertEquals(118, EnterKey.WEB_DOT_RIGHT - EnterKey.WEB_DOT_LEFT, 0);
    assertEquals(16, EnterKey.WEB_DOT_LEFT - EnterKey.WEB_SPACE_RIGHT, 0);
    assertEquals(16, EnterKey.WEB_BLUE_LEFT - EnterKey.WEB_DOT_RIGHT, 0);
    // The space bar is wider than the upstream 579 minus the dot slot: it
    // takes the width the narrower blue key gives up.
    assertTrue(EnterKey.WEB_SPACE_RIGHT - 300 > 579 - 134);
  }

  @Test public void otherFieldsKeepTheBottomRow() {
    assertFalse(EnterKey.webDot(TEXT));
    assertFalse(
        EnterKey.webDot(
            InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_EMAIL_ADDRESS));
    assertFalse(
        EnterKey.webDot(
            InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_WEB_EMAIL_ADDRESS));
    assertFalse(
        EnterKey.webDot(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_PASSWORD));
    assertFalse(
        EnterKey.webDot(
            InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_WEB_PASSWORD));
    assertFalse(EnterKey.webDot(WEB | InputType.TYPE_TEXT_FLAG_MULTI_LINE));
    assertFalse(EnterKey.webDot(InputType.TYPE_CLASS_NUMBER));
  }

  private static final int WEB =
""",
    marker="goDrawsTheRightArrow",
)

# ---------------------------------------------------------------- visual tweak: magnifier and 123
# Jonás compared the Search key with current iOS: the magnifying glass was
# far too large, and the "123" mode label too small. The glass shrinks to
# the iOS size, centred on the blue key; the three-character mode labels
# ("123", and coherently "ABC" / "#+=" on the other pages) grow from 42 to
# 52 units. Key widths, the bottom row and all behaviour stay untouched.

edit(
    enter_key,
    """  static boolean searchIcon(int imeOptions, boolean searching) {""",
    """  // Visual tweak: iOS-sized magnifying glass and mode-key label, in the
  // board's 1179-unit coordinates. The glass spans about 50 units across
  // (circle plus handle), not the earlier 76.
  static final float SEARCH_ICON_CENTER = -6;
  static final float SEARCH_ICON_RADIUS = 20.5f;
  static final float SEARCH_ICON_HANDLE_FROM = 8;
  static final float SEARCH_ICON_HANDLE_TO = 23.5f;
  static final float SEARCH_ICON_STROKE = 4.5f;
  static final float MODE_LABEL_SIZE = 52;

  static boolean searchIcon(int imeOptions, boolean searching) {""",
    marker="SEARCH_ICON_RADIUS",
)
edit(
    view,
    """              paint.setStrokeWidth(6.5f);
              paint.setStrokeCap(Paint.Cap.ROUND);
              paint.setStrokeJoin(Paint.Join.ROUND);
              c.drawCircle(-10, -10, 31, paint);
              c.drawLine(13, 13, 35, 35, paint);""",
    """              paint.setStrokeWidth(EnterKey.SEARCH_ICON_STROKE);
              paint.setStrokeCap(Paint.Cap.ROUND);
              paint.setStrokeJoin(Paint.Join.ROUND);
              c.drawCircle(
                  EnterKey.SEARCH_ICON_CENTER,
                  EnterKey.SEARCH_ICON_CENTER,
                  EnterKey.SEARCH_ICON_RADIUS,
                  paint);
              c.drawLine(
                  EnterKey.SEARCH_ICON_HANDLE_FROM,
                  EnterKey.SEARCH_ICON_HANDLE_FROM,
                  EnterKey.SEARCH_ICON_HANDLE_TO,
                  EnterKey.SEARCH_ICON_HANDLE_TO,
                  paint);""",
    marker="EnterKey.SEARCH_ICON_RADIUS",
)
edit(
    view,
    "    paint.setTextSize(label.length() > 2 ? 42 : 64);\n",
    "    paint.setTextSize(label.length() > 2 ? EnterKey.MODE_LABEL_SIZE : 64);\n",
    marker="EnterKey.MODE_LABEL_SIZE",
)
edit(
    enter_test,
    "  private static final int WEB =\n",
    """  @Test public void searchGlassAndModeLabelMatchIosSizes() {
    float span = EnterKey.SEARCH_ICON_HANDLE_TO
        - (EnterKey.SEARCH_ICON_CENTER - EnterKey.SEARCH_ICON_RADIUS);
    assertTrue(span >= 48 && span <= 54);
    assertTrue(EnterKey.SEARCH_ICON_STROKE < 6.5f);
    assertTrue(EnterKey.MODE_LABEL_SIZE > 42 && EnterKey.MODE_LABEL_SIZE <= 56);
  }

  private static final int WEB =
""",
    marker="searchGlassAndModeLabelMatchIosSizes",
)

# ---------------------------------------------------------------- visual tweak: microphone
# Jonás supplied a slimmer microphone glyph (24x24 viewBox, currentColor)
# and asked for it in place of the main microphone. The geometry below
# redraws that shape with Canvas shapes at the same place and the same
# total size as before (56 wide, 80 tall): a narrower filled capsule, a
# thinner open arc band below, a stem and a horizontal foot, all in the
# icon ink (black on light, white on the dark board, through
# fill(Color.BLACK)), with no background drawn. Listening keeps its disc
# and shows the same glyph a touch larger. Dictation behaviour is
# untouched, as is the outline microphone in the emoji panel's row.

edit(
    enter_key,
    "  static final float MODE_LABEL_SIZE = 52;\n",
    """  static final float MODE_LABEL_SIZE = 52;
  // Main microphone glyph supplied by Jonás, board coordinates: 56 wide,
  // 80 tall, centred on the dictation spot, capsule narrower than before.
  static final float MIC_ICON_HALF_WIDTH = 28;
  static final float MIC_ICON_TOP = -40;
  static final float MIC_ICON_BOTTOM = 40;
  static final float MIC_CAPSULE_HALF_WIDTH = 13.33f;
  static final float MIC_LISTENING_SCALE = 1.08f;
""",
    marker="MIC_ICON_HALF_WIDTH",
)
edit(
    view,
    """    if (listening) {
      fill(Color.BLACK);
      c.drawRoundRect(new RectF(-14.4f, -41.4f, 14.4f, 16.4f), 14.4f, 14.4f, paint);
    }
    stroke(4.8f);
    c.drawRoundRect(new RectF(-12, -39, 12, 14), 13, 13, paint);
    Path p = new Path();
    p.moveTo(-25, -7);
    p.lineTo(-25, 6);
    p.cubicTo(-25, 42, 25, 42, 25, 6);
    p.lineTo(25, -7);
    c.drawPath(p, paint);
    c.drawLine(0, 31, 0, 40, paint);
    c.drawLine(-17, 40, 17, 40, paint);""",
    """    // Supplied microphone glyph, drawn as filled Canvas shapes in the
    // icon ink on a transparent ground: black on the light board, white
    // on the dark one. Same 56x80 box as before, slimmer inside.
    fill(Color.BLACK);
    if (listening) {
      c.scale(EnterKey.MIC_LISTENING_SCALE, EnterKey.MIC_LISTENING_SCALE);
    }
    c.drawRoundRect(
        new RectF(
            -EnterKey.MIC_CAPSULE_HALF_WIDTH,
            EnterKey.MIC_ICON_TOP,
            EnterKey.MIC_CAPSULE_HALF_WIDTH,
            8.89f),
        EnterKey.MIC_CAPSULE_HALF_WIDTH,
        EnterKey.MIC_CAPSULE_HALF_WIDTH,
        paint);
    Path micArc = new Path();
    micArc.moveTo(EnterKey.MIC_ICON_HALF_WIDTH, -4.44f);
    micArc.arcTo(new RectF(-28, -32.22f, 28, 23.33f), 0, 180, false);
    micArc.arcTo(new RectF(-21.11f, -25.56f, 21.11f, 16.67f), 180, -180, false);
    micArc.close();
    c.drawPath(micArc, paint);
    c.drawCircle(-24.44f, -4.44f, 3.33f, paint);
    c.drawCircle(24.44f, -4.44f, 3.33f, paint);
    c.drawRect(-5.56f, 16.67f, 5.56f, 33.33f, paint);
    c.drawRoundRect(
        new RectF(-13.33f, 33.33f, 13.33f, EnterKey.MIC_ICON_BOTTOM),
        3.33f,
        3.33f,
        paint);""",
    marker="EnterKey.MIC_ICON_HALF_WIDTH",
)
edit(
    enter_test,
    "  private static final int WEB =\n",
    """  @Test public void microphoneIconMatchesSuppliedSize() {
    assertEquals(56, EnterKey.MIC_ICON_HALF_WIDTH * 2, 0);
    assertEquals(80, EnterKey.MIC_ICON_BOTTOM - EnterKey.MIC_ICON_TOP, 0);
    assertTrue(EnterKey.MIC_CAPSULE_HALF_WIDTH * 2 < 32);
    assertTrue(EnterKey.MIC_LISTENING_SCALE > 1);
  }

  private static final int WEB =
""",
    marker="microphoneIconMatchesSuppliedSize",
)

# ---------------------------------------------------------------- visual tweak: suggestion gray
# Jonás compared the advised words with current iOS: there they are gray
# (and a touch smaller); here they were white on the dark board. He asked
# for gray only, same size. Only the strip's advised words change colour:
# the highlighted correction, dictation, the paste offer and a suggested
# emoji keep the ink colour, and separators, size and layout are untouched.
# The drawing edit itself sits in the change-1 strip edit above, whose
# replacement it extends, so a second run still finds it applied.
# The grays are the iOS secondary-label tones: readable on the light board
# and clearly gray, not white, on the dark one. fill() passes both through
# unchanged in the dark theme (neither is in its remapping list).

edit(
    enter_key,
    "  static final float MIC_LISTENING_SCALE = 1.08f;\n",
    """  static final float MIC_LISTENING_SCALE = 1.08f;
  // Advised words in the strip, gray like current iOS, same size.
  static final int SUGGESTION_GRAY_DARK = 0xff98989f;
  static final int SUGGESTION_GRAY_LIGHT = 0xff6c6c72;
""",
    marker="SUGGESTION_GRAY_DARK",
)
edit(
    enter_test,
    "  private static final int WEB =\n",
    """  @Test public void suggestionWordsAreGrayLikeIos() {
    for (int gray : new int[] {EnterKey.SUGGESTION_GRAY_DARK, EnterKey.SUGGESTION_GRAY_LIGHT}) {
      int r = (gray >> 16) & 0xff, g = (gray >> 8) & 0xff, b = gray & 0xff;
      assertTrue(r > 0x40 && r < 0xc0);
      assertTrue(Math.abs(r - g) <= 4 && Math.abs(g - b) <= 8);
    }
    assertTrue(EnterKey.SUGGESTION_GRAY_DARK != EnterKey.SUGGESTION_GRAY_LIGHT);
  }

  private static final int WEB =
""",
    marker="suggestionWordsAreGrayLikeIos",
)

# ---------------------------------------------------------------- visual tweak: email chevron
# Jonás compared the email row with current iOS: there the right key is an
# ordinary gray key with a thin ">" chevron. Jonás wants that chevron lit
# white always, empty field included, with no dim state. Here an
# email field with the Go action drew the blue key with the long arrow.
# Only that case changes: web address fields keep the narrow blue key with
# the thin arrow and dot, Search keeps its magnifying glass, and Send,
# Done, Next and a plain return are untouched. The tap still performs the
# same editor action; only the drawing changes, nothing is blocked, and
# the field's text is never read, stored or learned for this.

edit(
    enter_key,
    """  /**
   * Fork change 7: true when the keyboard hides itself after Enter.""",
    """  /**
   * Visual tweak: true when the return key is the iOS email chevron: an
   * ordinary gray key with a thin ">" instead of the blue Go arrow. Only
   * email fields whose action is Go (the case that drew blue here); web
   * fields keep the blue arrow and Search its magnifying glass.
   */
  static boolean emailChevron(int inputType, int imeOptions) {
    if (!goIcon(imeOptions)) return false;
    if ((inputType & InputType.TYPE_MASK_CLASS) != InputType.TYPE_CLASS_TEXT) return false;
    int variation = inputType & InputType.TYPE_MASK_VARIATION;
    return variation == InputType.TYPE_TEXT_VARIATION_EMAIL_ADDRESS
        || variation == InputType.TYPE_TEXT_VARIATION_WEB_EMAIL_ADDRESS;
  }

  // Chevron glyph, board coordinates: thin ">", centred on the gray key.
  static final float EMAIL_CHEVRON_HALF_WIDTH = 13;
  static final float EMAIL_CHEVRON_HALF_HEIGHT = 24;
  static final float EMAIL_CHEVRON_STROKE = 5.5f;
  /**
   * Fork change 7: true when the keyboard hides itself after Enter.""",
    marker="emailChevron",
)

edit(
    view,
    """  public void setWebDotKey(boolean value) {
    if (webDotKey == value) return;
    webDotKey = value;
    invalidate();
  }""",
    """  public void setWebDotKey(boolean value) {
    if (webDotKey == value) return;
    webDotKey = value;
    invalidate();
  }

  // Visual tweak: email fields draw a gray key with a thin ">" chevron,
  // lit ink always, empty field included.
  private boolean emailEnter;

  public void setEmailEnter(boolean value) {
    if (emailEnter == value) return;
    emailEnter = value;
    invalidate();
  }""",
    marker="private boolean emailEnter;",
)
edit(
    view,
    "    goEnter = false;\n",
    "    goEnter = false;\n    emailEnter = false;\n",
    marker="emailEnter = false;",
)
# The email key is an ordinary gray key, never the blue primary key.
edit(
    view,
    """  private boolean blueEnter(Key k) {
    return imeMode && primaryEnter && !enterLabel.isEmpty() && k.label.equals("return");
  }""",
    """  private boolean blueEnter(Key k) {
    return imeMode
        && primaryEnter
        && !emailEnter
        && !enterLabel.isEmpty()
        && k.label.equals("return");
  }""",
    marker="!emailEnter",
)
edit(
    view,
    """            } else if (goEnter && blueEnter(k)) {""",
    """            } else if (emailEnter) {
              // Visual tweak: the iOS email chevron on the gray key, lit
              // ink always (white on the dark board), empty field included.
              fill(Color.BLACK);
              paint.setStyle(Paint.Style.STROKE);
              paint.setStrokeWidth(EnterKey.EMAIL_CHEVRON_STROKE);
              paint.setStrokeCap(Paint.Cap.ROUND);
              paint.setStrokeJoin(Paint.Join.ROUND);
              c.drawLine(
                  -EnterKey.EMAIL_CHEVRON_HALF_WIDTH,
                  -EnterKey.EMAIL_CHEVRON_HALF_HEIGHT,
                  EnterKey.EMAIL_CHEVRON_HALF_WIDTH,
                  0,
                  paint);
              c.drawLine(
                  EnterKey.EMAIL_CHEVRON_HALF_WIDTH,
                  0,
                  -EnterKey.EMAIL_CHEVRON_HALF_WIDTH,
                  EnterKey.EMAIL_CHEVRON_HALF_HEIGHT,
                  paint);
            } else if (goEnter && blueEnter(k)) {""",
    marker="the iOS email chevron",
)

# Service: decide the chevron from the field type and action only.
edit(
    service,
    """  @Override
  public void pickNextWord(String value) {""",
    """  /**
   * Visual tweak: the email chevron, lit always. Decided from the field
   * type and action only; the address itself is never read or stored.
   */
  private void refreshEmailEnter() {
    if (keyboard == null) return;
    EditorInfo info = getCurrentInputEditorInfo();
    keyboard.setEmailEnter(
        !searching
            && info != null
            && EnterKey.emailChevron(info.inputType, info.imeOptions));
  }

  @Override
  public void pickNextWord(String value) {""",
    marker="private void refreshEmailEnter()",
)
# Refresh with the strip, when the field opens, and clear it on close.
edit(
    service,
    "    keyboard.showNextWords(next);\n",
    "    keyboard.showNextWords(next);\n    refreshEmailEnter();\n",
    marker="refreshEmailEnter();\n    stripHandler",
)
edit(
    service,
    """      keyboard.setWebDotKey(
          !searching && info != null && EnterKey.webDot(info.inputType));""",
    """      keyboard.setWebDotKey(
          !searching && info != null && EnterKey.webDot(info.inputType));
      refreshEmailEnter();""",
    marker="EnterKey.webDot(info.inputType));\n      refreshEmailEnter();",
)
edit(
    service,
    "      keyboard.setWebDotKey(false);\n",
    "      keyboard.setWebDotKey(false);\n      keyboard.setEmailEnter(false);\n",
    marker="keyboard.setEmailEnter(false);",
)
edit(
    enter_test,
    "  private static final int WEB =\n",
    """  @Test public void emailGoDrawsTheChevron() {
    int email = InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_EMAIL_ADDRESS;
    int webEmail =
        InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_WEB_EMAIL_ADDRESS;
    assertTrue(EnterKey.emailChevron(email, EditorInfo.IME_ACTION_GO));
    assertTrue(EnterKey.emailChevron(webEmail, EditorInfo.IME_ACTION_GO));
    // Web address fields keep the blue arrow and dot; Search its glass.
    assertFalse(EnterKey.emailChevron(URI, EditorInfo.IME_ACTION_GO));
    assertFalse(EnterKey.emailChevron(WEB, EditorInfo.IME_ACTION_GO));
    assertFalse(EnterKey.emailChevron(email, EditorInfo.IME_ACTION_SEARCH));
    assertFalse(EnterKey.emailChevron(email, EditorInfo.IME_ACTION_SEND));
    assertFalse(EnterKey.emailChevron(email, EditorInfo.IME_ACTION_NEXT));
    assertFalse(EnterKey.emailChevron(email, EditorInfo.IME_ACTION_DONE));
    assertFalse(EnterKey.emailChevron(email, EditorInfo.IME_ACTION_UNSPECIFIED));
    assertFalse(
        EnterKey.emailChevron(
            email, EditorInfo.IME_ACTION_GO | EditorInfo.IME_FLAG_NO_ENTER_ACTION));
    assertFalse(EnterKey.emailChevron(TEXT, EditorInfo.IME_ACTION_GO));
    assertTrue(EnterKey.EMAIL_CHEVRON_STROKE >= 5 && EnterKey.EMAIL_CHEVRON_STROKE <= 6);
  }

  private static final int WEB =
""",
    marker="emailGoDrawsTheChevron",
)

# ---------------------------------------------------------------- visual tweak: centre capsule
# Jonás compared the centre suggestion capsule with current iOS: there the
# ends are fully rounded, like a pill; here the corner radius was 30 on a
# 136-unit-tall cell. Only the centre slot's highlighted capsule changes
# shape, to a radius of half its height. Colour, text, size and position
# are untouched, as are the side slots, the paste offer and dictation.

edit(
    enter_key,
    "  static final int SUGGESTION_GRAY_LIGHT = 0xff6c6c72;\n",
    """  static final int SUGGESTION_GRAY_LIGHT = 0xff6c6c72;
  // Centre suggestion capsule: pill ends, radius half the cell height.
  static final float SUGGESTION_CAPSULE_RADIUS_FRACTION = 0.5f;
""",
    marker="SUGGESTION_CAPSULE_RADIUS_FRACTION",
)
edit(
    view,
    "        c.drawRoundRect(cell, 30, 30, paint);",
    """        float capsuleRadius =
            i == 1 && !idleClip
                ? cell.height() * EnterKey.SUGGESTION_CAPSULE_RADIUS_FRACTION
                : 30;
        c.drawRoundRect(cell, capsuleRadius, capsuleRadius, paint);""",
    marker="EnterKey.SUGGESTION_CAPSULE_RADIUS_FRACTION",
)
edit(
    enter_test,
    "  private static final int WEB =\n",
    """  @Test public void centreSuggestionCapsuleIsAPill() {
    // Half the 136-unit cell height, well past the old radius of 30.
    assertEquals(0.5f, EnterKey.SUGGESTION_CAPSULE_RADIUS_FRACTION, 0);
    assertTrue(136 * EnterKey.SUGGESTION_CAPSULE_RADIUS_FRACTION > 30);
  }

  private static final int WEB =
""",
    marker="centreSuggestionCapsuleIsAPill",
)

# Suggestions stay as they were before the learned centre word: the quoted
# typed word on the left, the correction in the centre and the next
# candidate filling the third slot, with automatic accents ("estas" ->
# "estás" in the centre, "éstas" beside it). Learned next words and
# personal completions above are untouched; nothing learned puts the
# typed word itself in the centre.

composition_test = (
    ROOT / "ui-demo/app/src/test/java/hu/keyboard/proof/CompositionSessionTest.java"
)

edit(
    composition_test,
    """  @Test
  public void correctionAndImmediateUndo() {""",
    """  @Test
  public void accentedCorrectionTakesCentreAndFillsThreeSlots() {
    Editor e = new Editor();
    Pending p = new Pending();
    var s = new CompositionSession(e, p);
    java.util.List<CompositionSession.Suggestions> shown = new java.util.ArrayList<>();
    s.setListener(shown::add);
    s.reset(true);
    for (char ch : "estas".toCharArray()) s.type(String.valueOf(ch), 10, 20);
    p.callbacks
        .get(p.callbacks.size() - 1)
        .accept(
            new CompositionSession.Result(
                true,
                java.util.List.of(
                    new CompositionSession.Candidate("estás", 0.9f, true),
                    new CompositionSession.Candidate("éstas", 0.85f, true),
                    new CompositionSession.Candidate("estas", 0.8f, true))));
    CompositionSession.Suggestions last = shown.get(shown.size() - 1);
    assertEquals("estas", last.typed());
    assertEquals("estás", last.correction());
    assertEquals(java.util.List.of("éstas"), last.others());
    s.type(" ", 10, 20);
    assertEquals("estás ", e.text);
  }

  @Test
  public void correctionAndImmediateUndo() {""",
    marker="accentedCorrectionTakesCentreAndFillsThreeSlots",
)


# Landscape: the board is capped at 44% of the screen height, so on a wide
# phone the portrait board coordinates are squeezed vertically (boardHeight
# well under 1) and every glyph and icon came out flattened into an oval.
# Keys stay wide rectangles, as on an iPhone in landscape, but letters, icons
# and corner radii are counter-scaled so they keep their shape. Portrait
# draws exactly as before: boardHeight can land a hair under 1 there from
# pixel rounding, so compensation is gated on real landscape orientation
# (and, in the scale helpers, on a squash well under 1), never on that
# rounding. Touch geometry is untouched, so what is painted is still what
# is tapped.
edit(
    enter_key,
    "  static final float EMAIL_CHEVRON_STROKE = 5.5f;\n",
    """  static final float EMAIL_CHEVRON_STROKE = 5.5f;

  /**
   * Landscape glyph compensation: how much to shrink a letter or icon in
   * board coordinates so that, counter-scaled vertically by the board
   * squash, it lands at a readable size inside its wide, short key. No
   * squash (portrait) means no change at all.
   */
  static float glyphScale(float boardHeight) {
    // Portrait boardHeight can round to just under 1; that is not landscape
    // squash and must not shrink every glyph by the 0.82 factor at once.
    if (!(boardHeight > 0) || boardHeight >= 0.9f) return 1;
    return (float) (Math.sqrt(boardHeight) * 0.82);
  }

  /** Corner radius across the board, narrowed so corners stay round on screen. */
  static float cornerRadiusX(float radius, float boardHeight) {
    if (!(boardHeight > 0) || boardHeight >= 0.9f) return radius;
    return radius * boardHeight;
  }
""",
    marker="static float glyphScale(float boardHeight)",
)
edit(
    enter_test,
    "  @Test public void searchAndGoHideTheKeyboard() {",
    """  @Test public void landscapeGlyphsKeepTheirShape() {
    // Portrait: no squash, no compensation, corners exactly as drawn. Pixel
    // rounding can put portrait boardHeight a hair under 1; that alone must
    // not shrink letters, suggestions or icons.
    assertEquals(1, EnterKey.glyphScale(1), 0);
    assertEquals(1, EnterKey.glyphScale(0.99f), 0);
    assertEquals(1, EnterKey.glyphScale(0.95f), 0);
    assertEquals(1, EnterKey.glyphScale(1.2f), 0);
    assertEquals(26, EnterKey.cornerRadiusX(26, 1), 0);
    assertEquals(26, EnterKey.cornerRadiusX(26, 0.99f), 0);
    // A wide phone in landscape squashes the board to about a quarter: the
    // glyph shrinks in board coordinates so its counter-scaled height still
    // fits the short key, and corner radii narrow to stay round on screen.
    float glyph = EnterKey.glyphScale(0.25f);
    assertTrue(glyph > 0.35f && glyph < 0.45f);
    assertTrue(EnterKey.glyphScale(0.5f) > glyph);
    assertEquals(6.5f, EnterKey.cornerRadiusX(26, 0.25f), 0.001f);
  }

  @Test public void searchAndGoHideTheKeyboard() {""",
    marker="landscapeGlyphsKeepTheirShape",
)

# View helpers: counter-scale around a centre so the total transform for a
# glyph is uniform, whatever the board squash.
edit(
    view,
    "  private void drawBoard(Canvas c) {",
    """  /**
   * Vertical squash of the board: well under 1 only in real landscape.
   * Portrait returns 1 even when pixel rounding puts boardHeight a hair
   * under 1, so portrait letters, icons and corners draw exactly as before.
   */
  private float squash() {
    if (!imeMode) return 1;
    boolean landscape =
        getResources().getConfiguration().orientation
            == android.content.res.Configuration.ORIENTATION_LANDSCAPE;
    return landscape ? boardHeight : 1;
  }

  /**
   * Counter-scales the next glyph or icon around (cx, cy) so it is not
   * flattened by the landscape board squash. A no-op in portrait.
   */
  private void unsquash(Canvas c, float cx, float cy) {
    unsquash(c, cx, cy, 1);
  }

  private void unsquash(Canvas c, float cx, float cy, float extra) {
    float bh = squash();
    if (bh >= 1 || bh <= 0) return;
    float g = EnterKey.glyphScale(bh) * extra;
    c.translate(cx, cy);
    c.scale(g, g / bh);
    c.translate(-cx, -cy);
  }

  private void drawBoard(Canvas c) {""",
    marker="private void unsquash(Canvas c, float cx, float cy, float extra)",
)

# Board surface: separate corner extents across and down the board, so the
# top and bottom corners stay round instead of stretching into an oval.
edit(
    view,
    """  static void drawSurface(Canvas c, float top, float bottom, int tint, boolean dark, boolean joined) {
    Path outline = new Path();
    float shoulder = joined ? 0 : 86;
    outline.moveTo(shoulder, top);
    outline.cubicTo(shoulder * .32f, top, 0, top + shoulder * .28f, 0, top + shoulder * 1.24f);
    outline.lineTo(0, bottom - 208);
    outline.cubicTo(0, bottom - 67, 37, bottom, 144, bottom);
    outline.lineTo(W - 144, bottom);
    outline.cubicTo(W - 37, bottom, W, bottom - 67, W, bottom - 208);
    outline.lineTo(W, top + shoulder * 1.24f);
    outline.cubicTo(W, top + shoulder * .28f, W - shoulder * .32f, top, W - shoulder, top);""",
    """  static void drawSurface(
      Canvas c, float top, float bottom, int tint, boolean dark, boolean joined,
      float shoulderX, float shoulderY) {
    Path outline = new Path();
    float sx = joined ? 0 : shoulderX, sy = joined ? 0 : shoulderY;
    outline.moveTo(sx, top);
    outline.cubicTo(sx * .32f, top, 0, top + sy * .28f, 0, top + sy * 1.24f);
    outline.lineTo(0, bottom - 208 * sy / 86);
    outline.cubicTo(0, bottom - 67 * sy / 86, 37 * sx / 86, bottom, 144 * sx / 86, bottom);
    outline.lineTo(W - 144 * sx / 86, bottom);
    outline.cubicTo(
        W - 37 * sx / 86, bottom, W, bottom - 67 * sy / 86, W, bottom - 208 * sy / 86);
    outline.lineTo(W, top + sy * 1.24f);
    outline.cubicTo(W, top + sy * .28f, W - sx * .32f, top, W - sx, top);""",
    marker="float shoulderX, float shoulderY",
)
edit(
    view,
    "    drawSurface(c, top, H, paint.getColor(), dark, emojiSearch);",
    "    drawSurface(c, top, H, paint.getColor(), dark, emojiSearch,\n"
    "        86 * Math.min(1, squash()), 86);",
    marker="86 * Math.min(1, squash())",
)
embedded_emoji = JAVA / "EmbeddedEmojiView.java"
edit(
    embedded_emoji,
    """    KeyboardProofView.drawSurface(canvas, 0, getHeight() / scale,
        dark ? 0xcf333333 : 0xdde3e3e5, dark, false);""",
    """    // Landscape: narrower top corners, so the panel is not one wide oval.
    float shoulder = getWidth() > getHeight() ? 34 : 86;
    KeyboardProofView.drawSurface(canvas, 0, getHeight() / scale,
        dark ? 0xcf333333 : 0xdde3e3e5, dark, false, shoulder, shoulder);""",
    marker="float shoulder = getWidth() > getHeight() ? 34 : 86;",
)

# Key corners, strip capsule and strip words.
edit(
    view,
    "      c.drawRoundRect(k.rect, 26, 26, paint);",
    "      c.drawRoundRect(k.rect, EnterKey.cornerRadiusX(26, squash()), 26, paint);",
    count=2,
    marker="EnterKey.cornerRadiusX(26, squash())",
)
edit(
    view,
    "        c.drawRoundRect(cell, capsuleRadius, capsuleRadius, paint);",
    "        c.drawRoundRect(\n"
    "            cell, EnterKey.cornerRadiusX(capsuleRadius, squash()), capsuleRadius, paint);",
    marker="EnterKey.cornerRadiusX(capsuleRadius, squash())",
)
edit(
    view,
    """      paint.setTextAlign(Paint.Align.CENTER);
      c.drawText(value, cell.centerX(), cell.centerY() + size * 0.36f, paint);""",
    """      paint.setTextAlign(Paint.Align.CENTER);
      c.save();
      unsquash(c, cell.centerX(), cell.centerY());
      c.drawText(value, cell.centerX(), cell.centerY() + size * 0.36f, paint);
      c.restore();""",
    marker="unsquash(c, cell.centerX(), cell.centerY());",
)

# Paste offer: thumbnail keeps its shape, title and subtitle are not flattened.
edit(
    view,
    """      float thumbSize = cell.height() - 20;
      float textWidth = Math.max(titleWidth, subtitleWidth);
      float startX = cell.centerX() - (thumbSize + 24 + textWidth) / 2;
      RectF dst = new RectF(startX, cell.top + 10, startX + thumbSize, cell.bottom - 10);
      c.save();
      Path clip = new Path();
      clip.addRoundRect(dst, 18, 18, Path.Direction.CW);""",
    """      float thumbSize = cell.height() - 20;
      float thumbWidth = thumbSize * Math.min(1, squash());
      float textWidth = Math.max(titleWidth, subtitleWidth);
      float startX = cell.centerX() - (thumbWidth + 24 + textWidth) / 2;
      RectF dst = new RectF(startX, cell.top + 10, startX + thumbWidth, cell.bottom - 10);
      c.save();
      Path clip = new Path();
      clip.addRoundRect(dst, EnterKey.cornerRadiusX(18, squash()), 18, Path.Direction.CW);""",
    marker="float thumbWidth = thumbSize * Math.min(1, squash());",
)
edit(
    view,
    "      textX = startX + thumbSize + 24;",
    "      textX = startX + thumbWidth + 24;",
    marker="textX = startX + thumbWidth + 24;",
)
edit(
    view,
    """    paint.setTextAlign(align);
    c.drawText(title, textX, cell.centerY() + (subtitle == null ? 15 : -6), paint);
    if (subtitle != null) {
      fill(Color.rgb(108, 108, 118));
      paint.setTypeface(font);
      paint.setTextSize(30);
      paint.setTextAlign(align);
      c.drawText(subtitle, textX, cell.centerY() + 36, paint);
    }""",
    """    paint.setTextAlign(align);
    c.save();
    unsquash(c, textX, cell.centerY());
    c.drawText(title, textX, cell.centerY() + (subtitle == null ? 15 : -6), paint);
    if (subtitle != null) {
      fill(Color.rgb(108, 108, 118));
      paint.setTypeface(font);
      paint.setTextSize(30);
      paint.setTextAlign(align);
      c.drawText(subtitle, textX, cell.centerY() + 36, paint);
    }
    c.restore();""",
    marker="unsquash(c, textX, cell.centerY());",
)

# Delete slider: track, thumb and its ring icon.
edit(
    view,
    """    fill(dark ? 0xff3c3c3e : 0xffd3d4da);
    c.drawRoundRect(row, 26, 26, paint);
    c.save();
    Path clip = new Path();
    clip.addRoundRect(row, 26, 26, Path.Direction.CW);""",
    """    fill(dark ? 0xff3c3c3e : 0xffd3d4da);
    c.drawRoundRect(row, EnterKey.cornerRadiusX(26, squash()), 26, paint);
    c.save();
    Path clip = new Path();
    clip.addRoundRect(row, EnterKey.cornerRadiusX(26, squash()), 26, Path.Direction.CW);""",
    marker="clip.addRoundRect(row, EnterKey.cornerRadiusX(26, squash())",
)
edit(
    view,
    """    paint.setShadowLayer(10, 0, 3, 0x40000000);
    c.drawRoundRect(thumb, 26, 26, paint);""",
    """    paint.setShadowLayer(10, 0, 3, 0x40000000);
    c.drawRoundRect(thumb, EnterKey.cornerRadiusX(26, squash()), 26, paint);""",
    marker="c.drawRoundRect(thumb, EnterKey.cornerRadiusX(26, squash())",
)
edit(
    view,
    """    c.save();
    c.translate(deleteThumbX, row.centerY());
    // Thin white ring round the icon, as in the reference concept.""",
    """    c.save();
    c.translate(deleteThumbX, row.centerY());
    unsquash(c, 0, 0, 0.85f);
    // Thin white ring round the icon, as in the reference concept.""",
    marker="unsquash(c, 0, 0, 0.85f);",
)

# Key preview, key labels, space label and key icons.
edit(
    view,
    "    p.addRoundRect(new RectF(left, headTop, right, headBottom), 34, 34, Path.Direction.CW);",
    "    p.addRoundRect(\n"
    "        new RectF(left, headTop, right, headBottom),\n"
    "        EnterKey.cornerRadiusX(34, squash()), 34, Path.Direction.CW);",
    marker="EnterKey.cornerRadiusX(34, squash())",
)
edit(
    view,
    """    paint.setTextSize(108);
    paint.setTextAlign(Paint.Align.CENTER);
    c.drawText(label, (left + right) / 2, headTop + (headBottom - headTop) * 0.5f + 38, paint);""",
    """    paint.setTextSize(108);
    paint.setTextAlign(Paint.Align.CENTER);
    c.save();
    unsquash(c, (left + right) / 2, (headTop + headBottom) / 2, 0.7f);
    c.drawText(label, (left + right) / 2, headTop + (headBottom - headTop) * 0.5f + 38, paint);
    c.restore();""",
    marker="unsquash(c, (left + right) / 2, (headTop + headBottom) / 2, 0.7f);",
)
edit(
    view,
    """    paint.setTextSize(label.length() > 2 ? EnterKey.MODE_LABEL_SIZE : 64);
    paint.setTextAlign(Paint.Align.CENTER);
    Paint.FontMetrics metrics = paint.getFontMetrics();
    c.drawText(label, k.rect.centerX(), k.rect.centerY() - (metrics.ascent + metrics.descent) / 2, paint);""",
    """    paint.setTextSize(label.length() > 2 ? EnterKey.MODE_LABEL_SIZE : 64);
    paint.setTextAlign(Paint.Align.CENTER);
    Paint.FontMetrics metrics = paint.getFontMetrics();
    c.save();
    unsquash(c, k.rect.centerX(), k.rect.centerY());
    c.drawText(label, k.rect.centerX(), k.rect.centerY() - (metrics.ascent + metrics.descent) / 2, paint);
    c.restore();""",
    marker="unsquash(c, k.rect.centerX(), k.rect.centerY());\n    c.drawText(label,",
)
edit(
    view,
    """    Paint.FontMetrics metrics = paint.getFontMetrics();
    c.drawText(value, k.rect.centerX(), k.rect.centerY() - (metrics.ascent + metrics.descent) / 2, paint);""",
    """    Paint.FontMetrics metrics = paint.getFontMetrics();
    c.save();
    unsquash(c, k.rect.centerX(), k.rect.centerY());
    c.drawText(value, k.rect.centerX(), k.rect.centerY() - (metrics.ascent + metrics.descent) / 2, paint);
    c.restore();""",
    marker="unsquash(c, k.rect.centerX(), k.rect.centerY());\n    c.drawText(value,",
)
edit(
    view,
    """  private void drawKeyIcon(Canvas c, Key k) {
    c.save();
    c.translate(k.rect.centerX(), k.rect.centerY());""",
    """  private void drawKeyIcon(Canvas c, Key k) {
    c.save();
    c.translate(k.rect.centerX(), k.rect.centerY());
    unsquash(c, 0, 0);""",
    marker="c.translate(k.rect.centerX(), k.rect.centerY());\n    unsquash(c, 0, 0);",
)

# Bottom row: private-field globe, emoji face and microphone.
edit(
    view,
    """      c.save();
      c.translate(127.5f, 2436);
      stroke(4);""",
    """      c.save();
      c.translate(127.5f, 2436);
      unsquash(c, 0, 0, 0.9f);
      stroke(4);""",
    marker="c.translate(bottomIconX(127.5f), bottomIconY(2436));\n      unsquash(c, 0, 0, 0.9f);",
)
edit(
    view,
    """  private void drawEmoji(Canvas c) {
    c.save();
    c.translate(127.5f, 2436);""",
    """  private void drawEmoji(Canvas c) {
    c.save();
    c.translate(127.5f, 2436);
    unsquash(c, 0, 0, 0.9f);""",
    marker="private void drawEmoji(Canvas c) {\n    c.save();\n    c.translate(bottomIconX(127.5f), bottomIconY(2436));\n    unsquash(c, 0, 0, 0.9f);",
)
edit(
    view,
    """      fill(Color.WHITE);
      paint.setShadowLayer(3, 0, 1.5f, 0x40000000);
      c.drawCircle(1051, 2433, 56, paint);
      paint.clearShadowLayer();""",
    """      fill(Color.WHITE);
      paint.setShadowLayer(3, 0, 1.5f, 0x40000000);
      c.save();
      unsquash(c, 1051, 2433, 0.9f);
      c.drawCircle(1051, 2433, 56, paint);
      c.restore();
      paint.clearShadowLayer();""",
    marker="unsquash(c, bottomIconX(1051), bottomIconY(2433), 0.9f);",
)
edit(
    view,
    """    c.save();
    c.translate(1051, 2433);
    // Supplied microphone glyph, drawn as""",
    """    c.save();
    c.translate(1051, 2433);
    unsquash(c, 0, 0, 0.9f);
    // Supplied microphone glyph, drawn as""",
    marker="c.translate(bottomIconX(1051), bottomIconY(2433));\n    unsquash(c, 0, 0, 0.9f);",
)

# Accent popup: corners and letters.
edit(
    view,
    """    paint.setShadowLayer(14, 0, 3, 0x40000000);
    c.drawRoundRect(popup.rect, 52, 52, paint);
    paint.clearShadowLayer();
    paint.setStyle(Paint.Style.STROKE);
    paint.setStrokeWidth(1.5f);
    paint.setColor(isDark() ? 0x30ffffff : 0x16000000);
    c.drawRoundRect(popup.rect, 52, 52, paint);""",
    """    paint.setShadowLayer(14, 0, 3, 0x40000000);
    c.drawRoundRect(popup.rect, EnterKey.cornerRadiusX(52, squash()), 52, paint);
    paint.clearShadowLayer();
    paint.setStyle(Paint.Style.STROKE);
    paint.setStrokeWidth(1.5f);
    paint.setColor(isDark() ? 0x30ffffff : 0x16000000);
    c.drawRoundRect(popup.rect, EnterKey.cornerRadiusX(52, squash()), 52, paint);""",
    marker="EnterKey.cornerRadiusX(52, squash())",
)
edit(
    view,
    "        c.drawRoundRect(cell.rect, 32, 32, paint);",
    "        c.drawRoundRect(cell.rect, EnterKey.cornerRadiusX(32, squash()), 32, paint);",
    marker="EnterKey.cornerRadiusX(32, squash())",
)
edit(
    view,
    """      paint.setTextSize(64);
      paint.setTextAlign(Paint.Align.CENTER);
      Paint.FontMetrics metrics = paint.getFontMetrics();
      c.drawText(value, cell.rect.centerX(), cell.rect.centerY() - (metrics.ascent + metrics.descent) / 2, paint);""",
    """      paint.setTextSize(64);
      paint.setTextAlign(Paint.Align.CENTER);
      Paint.FontMetrics metrics = paint.getFontMetrics();
      c.save();
      unsquash(c, cell.rect.centerX(), cell.rect.centerY());
      c.drawText(value, cell.rect.centerX(), cell.rect.centerY() - (metrics.ascent + metrics.descent) / 2, paint);
      c.restore();""",
    marker="unsquash(c, cell.rect.centerX(), cell.rect.centerY());",
)

# Window corners: cap by screen height too, so landscape is not one big oval.
edit(
    service,
    "    shape.setCornerRadius(width() * 96f / 1179f);",
    "    shape.setCornerRadius(\n"
    "        Math.min(width() * 96f / 1179f,\n"
    "            getResources().getDisplayMetrics().heightPixels * 0.06f));",
    marker="getResources().getDisplayMetrics().heightPixels * 0.06f",
)



# Suggestions as before: quoted typed word on the left, accented correction
# in the centre and the next candidate filling the third slot. The test
# confidences must clear the known-word accent margin (0.1) in float:
# 0.9f - 0.8f is just under it, so the correction never fired.
edit(
    composition_test,
    'new CompositionSession.Candidate("estás", 0.9f, true),',
    'new CompositionSession.Candidate("estás", 0.95f, true),',
    marker='new CompositionSession.Candidate("estás", 0.95f, true)',
)

# Landscape like the official iPhone photo: the board no longer stretches
# across the whole width. Keys sit in a centred board at 90% of the width
# with side margins of keyboard background, the board is taller (52% of
# the screen height), the blue Search/return key narrows with the board,
# 123 stays at the left of the bottom row, space stays centred, and the
# emoji and microphone sit outside the keys at the bottom corners.
# Portrait is untouched: fraction 1, same transform, same touch mapping.
edit(
    enter_key,
    "  static float glyphScale(float boardHeight) {",
    """  /** Landscape board width as a fraction of the screen, as on iOS. */
  static final float LANDSCAPE_BOARD_FRACTION = 0.90f;
  /** Landscape board height cap as a fraction of the screen height. */
  static final float LANDSCAPE_HEIGHT_FRACTION = 0.52f;

  static float glyphScale(float boardHeight) {""",
    marker="LANDSCAPE_BOARD_FRACTION",
)
edit(
    enter_test,
    "    assertEquals(6.5f, EnterKey.cornerRadiusX(26, 0.25f), 0.001f);",
    """    assertEquals(6.5f, EnterKey.cornerRadiusX(26, 0.25f), 0.001f);
    // Landscape board inset like iOS: side margins, taller than the old cap.
    assertTrue(EnterKey.LANDSCAPE_BOARD_FRACTION > 0.85f
        && EnterKey.LANDSCAPE_BOARD_FRACTION < 0.95f);
    assertTrue(EnterKey.LANDSCAPE_HEIGHT_FRACTION > 0.44f);""",
    marker="LANDSCAPE_HEIGHT_FRACTION > 0.44f",
)
edit(
    view,
    """  private float squash() {
    if (!imeMode) return 1;
    boolean landscape =
        getResources().getConfiguration().orientation
            == android.content.res.Configuration.ORIENTATION_LANDSCAPE;
    return landscape ? boardHeight : 1;
  }""",
    """  private boolean landscape() {
    return imeMode
        && getResources().getConfiguration().orientation
            == android.content.res.Configuration.ORIENTATION_LANDSCAPE;
  }

  /** Board width fraction: inset with side margins in landscape, full in portrait. */
  private float boardFraction() {
    return landscape() ? EnterKey.LANDSCAPE_BOARD_FRACTION : 1;
  }

  /** Bottom-corner icon centre in board coordinates, at the screen corner in landscape. */
  private float bottomIconX(float portraitX) {
    float fx = boardFraction();
    if (fx >= 1) return portraitX;
    float margin = W * (1 - fx) / 2;
    return ((portraitX < W / 2 ? 64 : W - 64) - margin) / fx;
  }

  private float squash() {
    // Divided by the board fraction so corner radii, drawn in board
    // coordinates, land round on screen after the horizontal inset.
    return landscape() ? boardHeight / boardFraction() : 1;
  }""",
    marker="private float boardFraction()",
)
edit(
    view,
    """  private void unsquash(Canvas c, float cx, float cy, float extra) {
    float bh = squash();
    if (bh >= 1 || bh <= 0) return;
    float g = EnterKey.glyphScale(bh) * extra;
    c.translate(cx, cy);
    c.scale(g, g / bh);
    c.translate(-cx, -cy);
  }""",
    """  private void unsquash(Canvas c, float cx, float cy, float extra) {
    float bh = landscape() ? boardHeight : 1;
    if (bh >= 1 || bh <= 0) return;
    float g = EnterKey.glyphScale(bh) * extra;
    c.translate(cx, cy);
    c.scale(g / boardFraction(), g / bh);
    c.translate(-cx, -cy);
  }""",
    marker="c.scale(g / boardFraction(), g / bh);",
)
edit(
    view,
    """    c.translate(0, shiftY + H * (1 - boardHeight));
    c.scale(1, boardHeight);""",
    """    float fx = boardFraction();
    if (fx < 1) {
      // Keyboard background across the full width, behind the side margins.
      drawingBoard = true;
      fill(BOARD);
      float topUnits = emojiSearch ? PANEL_TOP : 1652 - (stripVisible() ? STRIP : 0);
      float topScreen = shiftY + H * (1 - boardHeight) + topUnits * boardHeight;
      drawSurface(c, topScreen, shiftY + H, paint.getColor(), isDark(), emojiSearch, 34, 34);
      drawingBoard = false;
    }
    c.translate(W * (1 - fx) / 2, shiftY + H * (1 - boardHeight));
    c.scale(fx, boardHeight);""",
    marker="c.scale(fx, boardHeight);",
)
edit(
    view,
    "    float x = e.getX(index) / scale,",
    "    float x = (e.getX(index) / scale - W * (1 - boardFraction()) / 2) / boardFraction(),",
    marker="W * (1 - boardFraction()) / 2) / boardFraction()",
)
edit(
    view,
    "      c.translate(127.5f, 2436);",
    "      c.translate(bottomIconX(127.5f), 2436);",
    marker="c.translate(bottomIconX(127.5f), bottomIconY(2436));\n      unsquash",
)
edit(
    view,
    "  private void drawEmoji(Canvas c) {\n    c.save();\n    c.translate(127.5f, 2436);",
    "  private void drawEmoji(Canvas c) {\n    c.save();\n    c.translate(bottomIconX(127.5f), 2436);",
    marker="private void drawEmoji(Canvas c) {\n    c.save();\n    c.translate(bottomIconX(127.5f), bottomIconY(2436));",
)
edit(
    view,
    "      unsquash(c, 1051, 2433, 0.9f);\n      c.drawCircle(1051, 2433, 56, paint);",
    "      unsquash(c, bottomIconX(1051), 2433, 0.9f);\n"
    "      c.drawCircle(bottomIconX(1051), 2433, 56, paint);",
    marker="c.drawCircle(bottomIconX(1051), bottomIconY(2433), 56, paint);",
)
edit(
    view,
    "    c.translate(1051, 2433);",
    "    c.translate(bottomIconX(1051), 2433);",
    marker="c.translate(bottomIconX(1051), bottomIconY(2433));",
)
edit(
    service,
    "    return Math.min(wanted, Math.round(getResources().getDisplayMetrics().heightPixels * 0.44f));",
    """    boolean landscape =
        getResources().getConfiguration().orientation
            == android.content.res.Configuration.ORIENTATION_LANDSCAPE;
    float cap = landscape ? EnterKey.LANDSCAPE_HEIGHT_FRACTION : 0.44f;
    return Math.min(wanted, Math.round(getResources().getDisplayMetrics().heightPixels * cap));""",
    marker="EnterKey.LANDSCAPE_HEIGHT_FRACTION : 0.44f",
)



# Landscape exactly like the official photo: one full-width background with
# no inner rounded board outline, and the emoji/microphone level with the
# bottom key row outside the keys. Portrait keeps its surface and its
# below-row icons. Touch zones follow the painted landscape icons.
edit(
    enter_key,
    "  static final float LANDSCAPE_BOARD_FRACTION = 0.90f;",
    "  static final float LANDSCAPE_BOARD_FRACTION = 0.88f;",
    marker="LANDSCAPE_BOARD_FRACTION = 0.88f",
)
edit(
    enter_key,
    "  static final float LANDSCAPE_HEIGHT_FRACTION = 0.52f;",
    """  static final float LANDSCAPE_HEIGHT_FRACTION = 0.52f;
  /** Landscape emoji/microphone centre from the screen edge, outside the keys. */
  static final float LANDSCAPE_ICON_X = 42f;
  /** Landscape emoji/microphone centre: level with the bottom key row. */
  static final float LANDSCAPE_ICON_Y = 2280f;""",
    marker="LANDSCAPE_ICON_Y = 2280f",
)
edit(
    enter_test,
    "    assertTrue(EnterKey.LANDSCAPE_HEIGHT_FRACTION > 0.44f);",
    """    assertTrue(EnterKey.LANDSCAPE_HEIGHT_FRACTION > 0.44f);
    // Official landscape: icons outside the keys, level with the bottom row
    // (2214..2346), not below it as in portrait.
    assertTrue(EnterKey.LANDSCAPE_ICON_X < 64f);
    assertTrue(EnterKey.LANDSCAPE_ICON_Y > 2214f
        && EnterKey.LANDSCAPE_ICON_Y < 2346f);""",
    marker="LANDSCAPE_ICON_Y < 2346f",
)
edit(
    view,
    """  private float bottomIconX(float portraitX) {
    float fx = boardFraction();
    if (fx >= 1) return portraitX;
    float margin = W * (1 - fx) / 2;
    return ((portraitX < W / 2 ? 64 : W - 64) - margin) / fx;
  }""",
    """  private float bottomIconX(float portraitX) {
    float fx = boardFraction();
    if (fx >= 1) return portraitX;
    float margin = W * (1 - fx) / 2;
    float screenX = portraitX < W / 2
        ? EnterKey.LANDSCAPE_ICON_X : W - EnterKey.LANDSCAPE_ICON_X;
    return (screenX - margin) / fx;
  }

  /** Bottom icon centre height: bottom-row level in landscape, as before in portrait. */
  private float bottomIconY(float portraitY) {
    return landscape() ? EnterKey.LANDSCAPE_ICON_Y : portraitY;
  }""",
    marker="private float bottomIconY(float portraitY)",
)
edit(
    view,
    """    drawSurface(c, top, H, paint.getColor(), dark, emojiSearch,
        86 * Math.min(1, squash()), 86);""",
    """    // Landscape already painted one full-width background in onDraw; drawing
    // the inset board surface again would leave the inner rounded outline
    // the official keyboard does not have.
    if (!landscape() || emojiSearch)
      drawSurface(c, top, H, paint.getColor(), dark, emojiSearch,
          86 * Math.min(1, squash()), 86);""",
    marker="inner rounded outline",
)
edit(
    view,
    "      c.translate(bottomIconX(127.5f), 2436);",
    "      c.translate(bottomIconX(127.5f), bottomIconY(2436));",
    marker="c.translate(bottomIconX(127.5f), bottomIconY(2436));",
)
edit(
    view,
    "  private void drawEmoji(Canvas c) {\n    c.save();\n"
    "    c.translate(bottomIconX(127.5f), 2436);",
    "  private void drawEmoji(Canvas c) {\n    c.save();\n"
    "    c.translate(bottomIconX(127.5f), bottomIconY(2436));",
    marker="private void drawEmoji(Canvas c) {\n    c.save();\n    c.translate(bottomIconX(127.5f), bottomIconY(2436));",
)
edit(
    view,
    """      unsquash(c, bottomIconX(1051), 2433, 0.9f);
      c.drawCircle(bottomIconX(1051), 2433, 56, paint);""",
    """      unsquash(c, bottomIconX(1051), bottomIconY(2433), 0.9f);
      c.drawCircle(bottomIconX(1051), bottomIconY(2433), 56, paint);""",
    marker="c.drawCircle(bottomIconX(1051), bottomIconY(2433), 56, paint);",
)
edit(
    view,
    "    c.translate(bottomIconX(1051), 2433);",
    "    c.translate(bottomIconX(1051), bottomIconY(2433));",
    marker="c.translate(bottomIconX(1051), bottomIconY(2433));",
)
edit(
    view,
    "      if (y >= 2370) {",
    """      // Landscape icons sit beside the bottom row, outside the keys
      // (x < 18 or x > 1161 in board coordinates); portrait keeps the
      // below-row zone. Painted and tapped areas stay the same.
      if (y >= 2370 || (landscape() && y >= 2214 && (x < 18 || x > 1161))) {""",
    marker="landscape() && y >= 2214 && (x < 18 || x > 1161)",
)


# Landscape board lower, like the official photo: portrait reserves the
# strip below the bottom row (2346..2556) for the emoji/microphone, but in
# landscape those icons sit beside the row, so that reserve was dead space
# under the keys and the whole board rode high. Drop the landscape board by
# most of that reserve, cropping the empty area at the window bottom.
# Portrait and the emoji panel keep their exact position; touch follows.
edit(
    enter_key,
    "  static final float LANDSCAPE_ICON_Y = 2280f;",
    """  static final float LANDSCAPE_ICON_Y = 2280f;
  /** Landscape board drop in board units, into the empty below-row reserve. */
  static final float LANDSCAPE_DROP = 150f;""",
    marker="LANDSCAPE_DROP = 150f",
)
edit(
    enter_test,
    """    assertTrue(EnterKey.LANDSCAPE_ICON_Y > 2214f
        && EnterKey.LANDSCAPE_ICON_Y < 2346f);""",
    """    assertTrue(EnterKey.LANDSCAPE_ICON_Y > 2214f
        && EnterKey.LANDSCAPE_ICON_Y < 2346f);
    // Board dropped like the official: only a small margin (60 units)
    // remains under the bottom row instead of the portrait reserve (210).
    assertEquals(60f, 2556f - 2346f - EnterKey.LANDSCAPE_DROP, 0.001f);""",
    marker="2556f - 2346f - EnterKey.LANDSCAPE_DROP",
)
edit(
    view,
    """  /** Bottom icon centre height: bottom-row level in landscape, as before in portrait. */
  private float bottomIconY(float portraitY) {
    return landscape() ? EnterKey.LANDSCAPE_ICON_Y : portraitY;
  }""",
    """  /** Bottom icon centre height: bottom-row level in landscape, as before in portrait. */
  private float bottomIconY(float portraitY) {
    return landscape() ? EnterKey.LANDSCAPE_ICON_Y : portraitY;
  }

  /** Landscape board drop in pre-scale units; zero in portrait and emoji search. */
  private float boardDrop() {
    return landscape() && !emojiSearch ? EnterKey.LANDSCAPE_DROP * boardHeight : 0;
  }""",
    marker="private float boardDrop()",
)
edit(
    view,
    """      float topScreen = shiftY + H * (1 - boardHeight) + topUnits * boardHeight;
      drawSurface(c, topScreen, shiftY + H, paint.getColor(), isDark(), emojiSearch, 34, 34);""",
    """      float topScreen = shiftY + H * (1 - boardHeight) + boardDrop() + topUnits * boardHeight;
      drawSurface(c, topScreen, shiftY + H + boardDrop(), paint.getColor(), isDark(), emojiSearch, 34, 34);""",
    marker="shiftY + H + boardDrop()",
)
edit(
    view,
    "    c.translate(W * (1 - fx) / 2, shiftY + H * (1 - boardHeight));",
    "    c.translate(W * (1 - fx) / 2, shiftY + H * (1 - boardHeight) + boardDrop());",
    marker="H * (1 - boardHeight) + boardDrop());",
)
edit(
    view,
    """    float x = (e.getX(index) / scale - W * (1 - boardFraction()) / 2) / boardFraction(),
        screenY = e.getY(index) / scale,
        y = (screenY - shiftY - H * (1 - boardHeight)) / boardHeight;""",
    """    float x = (e.getX(index) / scale - W * (1 - boardFraction()) / 2) / boardFraction(),
        screenY = e.getY(index) / scale,
        y = (screenY - shiftY - H * (1 - boardHeight) - boardDrop()) / boardHeight;""",
    marker="H * (1 - boardHeight) - boardDrop()) / boardHeight",
)


# ---------------------------------------------------------------- visual tweak: Settings search glass
# Jonás compared the system Settings search with current iOS: there the blue
# key is the magnifying glass, but his POCO's Settings declares Done, so the
# key read "Listo". Only that field changes its drawing: the system Settings
# app (HyperOS/MIUI Settings keeps the com.android.settings package, and
# stock Android's Settings search lives in com.android.settings.intelligence)
# with a single-line text field whose action is Done draws the same glass as
# Search. The tap still performs Done exactly as before; only the drawing
# changes. Done everywhere else keeps its label, and Search, Go, email, the
# suggestion strip and both orientations are untouched.

edit(
    enter_key,
    """  static boolean searchIcon(int imeOptions, boolean searching) {
    if (searching) return true;
    if ((imeOptions & EditorInfo.IME_FLAG_NO_ENTER_ACTION) != 0) return false;
    return (imeOptions & EditorInfo.IME_MASK_ACTION) == EditorInfo.IME_ACTION_SEARCH;
  }""",
    """  static boolean searchIcon(int imeOptions, boolean searching) {
    if (searching) return true;
    if ((imeOptions & EditorInfo.IME_FLAG_NO_ENTER_ACTION) != 0) return false;
    return (imeOptions & EditorInfo.IME_MASK_ACTION) == EditorInfo.IME_ACTION_SEARCH;
  }

  /**
   * Visual tweak: true for the system Settings search field, which declares
   * Done ("Listo") where iOS draws the magnifying glass. HyperOS/MIUI
   * Settings keeps the com.android.settings package; stock Android's
   * Settings search lives in com.android.settings.intelligence. Only a
   * single-line text field whose action is Done counts, so other Settings
   * fields and Done everywhere else keep their label.
   */
  static boolean settingsSearch(String packageName, int imeOptions, int inputType) {
    if (!"com.android.settings".equals(packageName)
        && !"com.android.settings.intelligence".equals(packageName)) return false;
    if ((imeOptions & EditorInfo.IME_FLAG_NO_ENTER_ACTION) != 0) return false;
    if ((imeOptions & EditorInfo.IME_MASK_ACTION) != EditorInfo.IME_ACTION_DONE) return false;
    return (inputType & InputType.TYPE_MASK_CLASS) == InputType.TYPE_CLASS_TEXT
        && (inputType & InputType.TYPE_TEXT_FLAG_MULTI_LINE) == 0;
  }

  /** The magnifying glass for Search, and for Settings search declaring Done. */
  static boolean searchIcon(
      int imeOptions, int inputType, String packageName, boolean searching) {
    return searchIcon(imeOptions, searching)
        || settingsSearch(packageName, imeOptions, inputType);
  }""",
    marker="settingsSearch",
)
# Service: pass the field's package and type so Settings search gets the
# glass; the editor action performed on tap is unchanged.
edit(
    service,
    """      keyboard.setSearchEnter(
          EnterKey.searchIcon(info == null ? 0 : info.imeOptions, searching));""",
    """      keyboard.setSearchEnter(
          EnterKey.searchIcon(
              info == null ? 0 : info.imeOptions,
              info == null ? 0 : info.inputType,
              info == null ? null : info.packageName,
              searching));""",
    marker="info.packageName,\n              searching));",
)
edit(
    enter_test,
    "  private static final int WEB =\n",
    """  @Test public void settingsSearchDrawsTheMagnifyingGlass() {
    // His POCO's Settings search declares Done; iOS draws the glass there.
    assertTrue(
        EnterKey.settingsSearch("com.android.settings", EditorInfo.IME_ACTION_DONE, TEXT));
    assertTrue(
        EnterKey.settingsSearch(
            "com.android.settings.intelligence", EditorInfo.IME_ACTION_DONE, TEXT));
    assertTrue(
        EnterKey.searchIcon(
            EditorInfo.IME_ACTION_DONE, TEXT, "com.android.settings", false));
    // Search itself still draws the glass, in any app.
    assertTrue(
        EnterKey.searchIcon(
            EditorInfo.IME_ACTION_SEARCH, TEXT, "com.example.other", false));
  }

  @Test public void doneElsewhereKeepsItsLabel() {
    // Done outside Settings keeps "Listo"; other Settings actions untouched.
    assertFalse(
        EnterKey.settingsSearch("com.example.other", EditorInfo.IME_ACTION_DONE, TEXT));
    assertFalse(EnterKey.settingsSearch(null, EditorInfo.IME_ACTION_DONE, TEXT));
    assertFalse(
        EnterKey.settingsSearch("com.android.settings", EditorInfo.IME_ACTION_SEARCH, TEXT));
    assertFalse(
        EnterKey.settingsSearch("com.android.settings", EditorInfo.IME_ACTION_GO, TEXT));
    assertFalse(
        EnterKey.settingsSearch("com.android.settings", EditorInfo.IME_ACTION_SEND, TEXT));
    assertFalse(
        EnterKey.settingsSearch("com.android.settings", EditorInfo.IME_ACTION_NEXT, TEXT));
    assertFalse(
        EnterKey.settingsSearch(
            "com.android.settings",
            EditorInfo.IME_ACTION_DONE | EditorInfo.IME_FLAG_NO_ENTER_ACTION,
            TEXT));
    // Multi-line and non-text Settings fields are not the search field.
    assertFalse(
        EnterKey.settingsSearch(
            "com.android.settings",
            EditorInfo.IME_ACTION_DONE,
            TEXT | InputType.TYPE_TEXT_FLAG_MULTI_LINE));
    assertFalse(
        EnterKey.settingsSearch(
            "com.android.settings", EditorInfo.IME_ACTION_DONE, InputType.TYPE_CLASS_NUMBER));
    assertFalse(
        EnterKey.searchIcon(
            EditorInfo.IME_ACTION_DONE, TEXT, "com.example.other", false));
  }

  private static final int WEB =
""",
    marker="settingsSearchDrawsTheMagnifyingGlass",
)


print("Paste patch applied:" if changed else "Paste patch already applied, nothing changed.")
for name in changed:
    print(" -", name)
