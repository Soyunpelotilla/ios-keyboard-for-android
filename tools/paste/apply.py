#!/usr/bin/env python3
"""Fork change 1 (paste offers) applied to a fresh upstream checkout.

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


def edit(path, old, new, count=1):
    text = path.read_text(encoding="utf-8")
    if new in text:
        return  # already applied (several replacements contain their anchor)
    found = text.count(old)
    if found < count:
        raise SystemExit(f"PATCH ANCHOR MISSING in {path.relative_to(ROOT)}: {old[:90]!r}")
    path.write_text(text.replace(old, new, count), encoding="utf-8")
    changed.append(str(path.relative_to(ROOT)))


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
  private static final long CLIP_LIFETIME_MS = 90_000, SHOT_LIFETIME_MS = 300_000;
  private final PasteOffer pasteOffer = new PasteOffer();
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
    return kind + ":" + Integer.toHexString(value.hashCode()) + ":" + value.length();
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
   * Reads the clipboard only when offers are enabled. A genuine clip change fixes the copy time
   * and, if the keyboard is open in the app copied from, its label; merely reopening the keyboard
   * keeps the original time and never revives pasted or expired content.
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
      if (fromListener || !candidate.id.equals(clipSeenId)) {
        clipSeenId = candidate.id;
        clipSeenAt = System.currentTimeMillis();
        clipSource = fromListener && inputViewActive ? editorLabel() : null;
        if (fromListener) pasteOffer.forget(candidate.id);
      }
      candidate.eventAt = clipSeenAt;
      candidate.source = clipSource;
      return candidate;
    } catch (SecurityException denied) {
      return null;
    }
  }

  /** Only the latest screenshot of the last few minutes, queried at most every five seconds. */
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
      String preview = chosen.text.strip().replaceAll("\\\\s+", " ");
      title = preview.length() > 40 ? preview.substring(0, 40) : preview;
      subtitle = chosen.source == null ? null : getString(R.string.paste_from, chosen.source);
    } else {
      pasteKind = chosen == shot ? 3 : 2;
      title = getString(R.string.paste_photo);
      subtitle = getString(chosen == shot ? R.string.paste_screenshot : R.string.paste_image);
      thumb = thumbnail(chosen.id, chosen.uri);
    }
    keyboard.setPasteDisplay(title, subtitle, thumb);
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
      fill(Color.BLACK);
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
        "suggestions_note": "Tap a suggestion to insert it with a space. If clipboard offers are enabled, recently copied text or an image can be pasted from the strip. No clipboard history is stored, and what you already pasted is not offered again.",
        "paste_from": "Paste from %1$s",
        "paste_photo": "Photo",
        "paste_image": "Paste image",
        "paste_screenshot": "Paste screenshot",
        "offer_screenshots": "Offer recent screenshots",
        "screenshots_note": "Off by default. Turning it on asks for photo permission so the keyboard can offer only your latest screenshot from the last few minutes, with no history. It appears only in apps that accept pasted images.",
    },
    "values-es": {
        "offer_clipboard": "Ofrecer texto e imágenes copiados",
        "suggestions_note": "Toca una sugerencia para insertarla con un espacio. Si se activa, el texto o la imagen que acabas de copiar se puede pegar desde la franja. No se guarda historial y lo ya pegado no vuelve a salir.",
        "paste_from": "Pegar desde %1$s",
        "paste_photo": "Foto",
        "paste_image": "Pegar imagen",
        "paste_screenshot": "Pegar captura",
        "offer_screenshots": "Ofrecer capturas recientes",
        "screenshots_note": "Apagado por defecto. Al activarlo pide permiso de fotos para ofrecer solo tu última captura de los últimos minutos, sin historial. Solo sale en apps que aceptan pegar imágenes.",
    },
    "values-hu": {
        "offer_clipboard": "Másolt szöveg és kép felajánlása",
        "suggestions_note": "Koppints egy javaslatra a szóközzel való beillesztéshez. Bekapcsolva a frissen másolt szöveg vagy kép a sávból beilleszthető. Nincs előzmény, és a már beillesztett tartalom nem jelenik meg újra.",
        "paste_from": "Beillesztés innen: %1$s",
        "paste_photo": "Fotó",
        "paste_image": "Kép beillesztése",
        "paste_screenshot": "Képernyőkép beillesztése",
        "offer_screenshots": "Friss képernyőképek felajánlása",
        "screenshots_note": "Alapból kikapcsolva. Bekapcsoláskor fotóengedélyt kér, hogy csak az utolsó percek legfrissebb képernyőképét ajánlja fel, előzmény nélkül. Csak képet fogadó alkalmazásokban jelenik meg.",
    },
    "values-de": {
        "offer_clipboard": "Kopierten Text und Bilder anbieten",
        "suggestions_note": "Tippe auf einen Vorschlag, um ihn mit Leerzeichen einzufügen. Bei aktivierter Zwischenablage kann frisch kopierter Text oder ein Bild aus der Leiste eingefügt werden. Es wird kein Verlauf gespeichert, und Eingefügtes wird nicht erneut angeboten.",
        "paste_from": "Einfügen aus %1$s",
        "paste_photo": "Foto",
        "paste_image": "Bild einfügen",
        "paste_screenshot": "Screenshot einfügen",
        "offer_screenshots": "Aktuelle Screenshots anbieten",
        "screenshots_note": "Standardmäßig aus. Beim Einschalten wird die Fotoerlaubnis erfragt, um nur den neuesten Screenshot der letzten Minuten anzubieten, ohne Verlauf. Nur in Apps, die eingefügte Bilder annehmen.",
    },
    "values-fr": {
        "offer_clipboard": "Proposer le texte et les images copiés",
        "suggestions_note": "Touchez une suggestion pour l’insérer avec une espace. Si activé, le texte ou l’image copiés à l’instant peuvent être collés depuis la barre. Aucun historique n’est conservé et ce qui a déjà été collé ne réapparaît pas.",
        "paste_from": "Coller depuis %1$s",
        "paste_photo": "Photo",
        "paste_image": "Coller l’image",
        "paste_screenshot": "Coller la capture",
        "offer_screenshots": "Proposer les captures récentes",
        "screenshots_note": "Désactivé par défaut. L’activation demande l’accès aux photos pour proposer uniquement votre dernière capture des dernières minutes, sans historique. Uniquement dans les apps qui acceptent les images collées.",
    },
    "values-it": {
        "offer_clipboard": "Proponi testo e immagini copiati",
        "suggestions_note": "Tocca un suggerimento per inserirlo con uno spazio. Se attivato, il testo o l’immagine appena copiati possono essere incollati dalla barra. Nessuna cronologia viene salvata e ciò che hai già incollato non viene riproposto.",
        "paste_from": "Incolla da %1$s",
        "paste_photo": "Foto",
        "paste_image": "Incolla immagine",
        "paste_screenshot": "Incolla screenshot",
        "offer_screenshots": "Proponi screenshot recenti",
        "screenshots_note": "Disattivato per impostazione predefinita. Attivandolo chiede il permesso foto per proporre solo l’ultimo screenshot degli ultimi minuti, senza cronologia. Solo nelle app che accettano immagini incollate.",
    },
    "values-pt-rBR": {
        "offer_clipboard": "Sugerir texto e imagens copiados",
        "suggestions_note": "Toque em uma sugestão para inseri-la com um espaço. Se ativado, o texto ou a imagem recém-copiados podem ser colados pela barra. Não há histórico e o que já foi colado não aparece de novo.",
        "paste_from": "Colar de %1$s",
        "paste_photo": "Foto",
        "paste_image": "Colar imagem",
        "paste_screenshot": "Colar captura de tela",
        "offer_screenshots": "Sugerir capturas recentes",
        "screenshots_note": "Desativado por padrão. Ao ativar, pede permissão de fotos para sugerir apenas sua captura mais recente dos últimos minutos, sem histórico. Só em apps que aceitam imagens coladas.",
    },
    "values-pl": {
        "offer_clipboard": "Proponuj skopiowany tekst i obrazy",
        "suggestions_note": "Dotknij podpowiedzi, aby wstawić ją ze spacją. Po włączeniu tej opcji świeżo skopiowany tekst lub obraz można wkleić z paska. Historia nie jest zapisywana, a wklejona treść nie pojawia się ponownie.",
        "paste_from": "Wklej z %1$s",
        "paste_photo": "Zdjęcie",
        "paste_image": "Wklej obraz",
        "paste_screenshot": "Wklej zrzut ekranu",
        "offer_screenshots": "Proponuj świeże zrzuty ekranu",
        "screenshots_note": "Domyślnie wyłączone. Włączenie prosi o dostęp do zdjęć, aby proponować tylko najnowszy zrzut z ostatnich minut, bez historii. Tylko w aplikacjach przyjmujących wklejane obrazy.",
    },
    "values-nl": {
        "offer_clipboard": "Gekopieerde tekst en afbeeldingen aanbieden",
        "suggestions_note": "Tik op een suggestie om die met een spatie in te voegen. Indien ingeschakeld kan net gekopieerde tekst of een afbeelding vanuit de balk worden geplakt. Er wordt geen geschiedenis bewaard en wat al geplakt is, verschijnt niet opnieuw.",
        "paste_from": "Plakken vanuit %1$s",
        "paste_photo": "Foto",
        "paste_image": "Afbeelding plakken",
        "paste_screenshot": "Screenshot plakken",
        "offer_screenshots": "Recente screenshots aanbieden",
        "screenshots_note": "Standaard uit. Inschakelen vraagt fototoestemming om alleen je nieuwste screenshot van de laatste minuten aan te bieden, zonder geschiedenis. Alleen in apps die geplakte afbeeldingen accepteren.",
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

# ---------------------------------------------------------------- privacy doc
privacy = ROOT / "PRIVACY.md"
edit(
    privacy,
    "| Optional clipboard suggestion | Reads the Android clipboard locally; off by default |",
    "| Optional clipboard suggestion | Reads the Android clipboard locally; off by default |\n"
    "| Optional recent-screenshot offer (fork change) | Photo permission only when enabled; "
    "reads only the latest screenshot from the last few minutes, locally, with no history |",
)

print("Paste patch applied:" if changed else "Paste patch already applied, nothing changed.")
for name in changed:
    print(" -", name)
