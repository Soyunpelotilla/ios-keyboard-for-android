#!/usr/bin/env python3
"""Fork changes 1 (paste offers), 2 (delete slider) and 3 (next-word prediction)
on a fresh upstream checkout.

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

  public void showNextWords(List<String> values) {
    nextWords = new String[3];
    if (values != null)
      for (int i = 0; i < Math.min(3, values.size()); i++) nextWords[i] = values.get(i);
    if (stripShown && hasNextWords()) stripLatched = true;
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
)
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
    if (privateEditor) return stripShown && stripLatched && !passwordEditor && !emojiSearch;""",
)
edit(
    view,
    """    suggestions = CompositionSession.Suggestions.NONE;
    enterLabel = action;""",
    """    suggestions = CompositionSession.Suggestions.NONE;
    nextWords = new String[3];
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
      if (value != null) output.pickNextWord(value);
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
)
edit(
    service,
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
    keyboard.showSuggestions(privateField ? CompositionSession.Suggestions.NONE : shown, preview);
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
)
edit(
    service,
    """      keyboard.showSuggestions(CompositionSession.Suggestions.NONE, null);""",
    """      keyboard.showSuggestions(CompositionSession.Suggestions.NONE, null);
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
    String before = beforeText.toString();
    int end = before.length();
    while (end > 0 && (before.charAt(end - 1) == ' ' || before.charAt(end - 1) == '\\t')) end--;
    if (end == 0)
      return NextWords.suggest(settings.language(), "", capitalsAtCursor());
    char last = before.charAt(end - 1);
    // Mid-word or after a number the strip belongs to completions, not next words.
    if (Character.isLetterOrDigit(last)) return List.of();
    boolean sentenceStart =
        last == '.' || last == '!' || last == '?' || last == '…' || last == '\\n'
            || last == '¿' || last == '¡' || last == '"' || last == '«' || last == '(';
    String previous = sentenceStart ? "" : previousWord(before.substring(0, end));
    return NextWords.suggest(
        settings.language(), previous, sentenceStart && capitalsAtCursor());
  }

  /** Last word before the cursor, keeping inner apostrophes and hyphens. */
  private static String previousWord(String before) {
    int end = before.length();
    while (end > 0 && !Character.isLetter(before.codePointBefore(end)))
      end = before.offsetByCodePoints(end, -1);
    int start = end;
    while (start > 0) {
      int cp = before.codePointBefore(start);
      if (!Character.isLetter(cp) && cp != '\\'' && cp != '’' && cp != '-') break;
      start = before.offsetByCodePoints(start, -1);
    }
    while (start < end && !Character.isLetter(before.codePointAt(start)))
      start = before.offsetByCodePoints(start, 1);
    return before.substring(start, end);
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
        "next_word_note": "When no word is being typed, the strip offers likely next words from fixed lists for the typing language. It does not learn from what you write and stores nothing.",
    },
    "values-es": {
        "next_word": "Sugerencias de palabra siguiente",
        "next_word_note": "Sin palabra en curso, la franja ofrece palabras siguientes probables de listas fijas del idioma. No aprende de lo que escribes ni guarda nada.",
    },
    "values-hu": {
        "next_word": "Következő szó javaslatai",
        "next_word_note": "Ha nem írsz éppen szót, a sáv a nyelv rögzített listáiból ajánl valószínű következő szavakat. Nem tanul abból, amit írsz, és semmit sem tárol.",
    },
    "values-de": {
        "next_word": "Vorschläge für das nächste Wort",
        "next_word_note": "Ohne laufendes Wort bietet die Leiste wahrscheinliche nächste Wörter aus festen Listen der Sprache. Sie lernt nicht aus deinem Schreiben und speichert nichts.",
    },
    "values-fr": {
        "next_word": "Suggestions du mot suivant",
        "next_word_note": "Sans mot en cours, la barre propose des mots suivants probables issus de listes fixes de la langue. Elle n’apprend pas de ce que vous écrivez et ne conserve rien.",
    },
    "values-it": {
        "next_word": "Suggerimenti per la parola successiva",
        "next_word_note": "Senza una parola in corso, la barra propone parole successive probabili da liste fisse della lingua. Non impara da ciò che scrivi e non conserva nulla.",
    },
    "values-pt-rBR": {
        "next_word": "Sugestões da próxima palavra",
        "next_word_note": "Sem uma palavra em curso, a barra oferece próximas palavras prováveis de listas fixas do idioma. Não aprende com o que você escreve nem guarda nada.",
    },
    "values-pl": {
        "next_word": "Podpowiedzi następnego słowa",
        "next_word_note": "Gdy nie wpisujesz słowa, pasek proponuje prawdopodobne następne słowa ze stałych list języka. Nie uczy się z tego, co piszesz, i niczego nie zapisuje.",
    },
    "values-nl": {
        "next_word": "Suggesties voor het volgende woord",
        "next_word_note": "Zonder lopend woord biedt de balk waarschijnlijke volgende woorden uit vaste lijsten van de taal. Hij leert niet van wat je schrijft en bewaart niets.",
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

# ---------------------------------------------------------------- privacy doc
privacy = ROOT / "PRIVACY.md"
edit(
    privacy,
    "| Optional clipboard suggestion | Reads the Android clipboard locally; off by default |",
    "| Optional clipboard suggestion | Reads the Android clipboard locally; off by default |\n"
    "| Optional recent-screenshot offer (fork change) | Photo permission only when enabled; "
    "reads only the latest screenshot from the last few minutes, locally, with no history |",
)
edit(
    privacy,
    "reads only the latest screenshot from the last few minutes, locally, with no history |",
    "reads only the latest screenshot from the last few minutes, locally, with no history |\n"
    "| Next-word suggestions (fork change) | Fixed word lists per language, locally; "
    "does not learn from or store typed text |",
)

print("Paste patch applied:" if changed else "Paste patch already applied, nothing changed.")
for name in changed:
    print(" -", name)
