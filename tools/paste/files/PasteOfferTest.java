// SPDX-License-Identifier: GPL-3.0-only
package hu.keyboard.proof;

import static org.junit.Assert.*;

import org.junit.Test;

public final class PasteOfferTest {
  @Test
  public void reopeningDoesNotRestartTheLifetime() {
    PasteOffer offer = new PasteOffer();
    assertTrue(offer.accept("clip:1", 1_000, 90_000, 1_000));
    // Seeing the same clipboard content again must not restart the window.
    assertTrue(offer.accept("clip:1", 80_000, 90_000, 80_000));
    assertFalse(offer.accept("clip:1", 91_000, 90_000, 91_000));
  }

  @Test
  public void pastedContentIsNeverOfferedAgain() {
    PasteOffer offer = new PasteOffer();
    assertTrue(offer.accept("clip:2", 1_000, 90_000, 1_000));
    offer.consume("clip:2");
    assertFalse(offer.accept("clip:2", 2_000, 90_000, 2_000));
    // Copying something new is offered normally.
    assertTrue(offer.accept("clip:3", 2_000, 90_000, 2_000));
    // Copying the same content again on purpose is a new copy and is offered again.
    offer.forget("clip:2");
    assertTrue(offer.accept("clip:2", 5_000, 90_000, 5_000));
  }

  @Test
  public void expiredScreenshotDoesNotComeBack() {
    PasteOffer offer = new PasteOffer();
    assertTrue(offer.accept("shot:7", 10_000, 300_000, 60_000));
    assertFalse(offer.accept("shot:7", 10_000, 300_000, 310_000));
    assertFalse(offer.accept("shot:7", 10_000, 300_000, 320_000));
    assertTrue(offer.accept("shot:8", 320_000, 300_000, 320_000));
  }

  @Test
  public void reopeningOffersAgainUntilItExpires() {
    PasteOffer offer = new PasteOffer();
    // Every opening offers the recent copy again, as before, until the original expiry.
    assertTrue(offer.accept("clip:again", 1_000, 90_000, 1_000));
    assertTrue(offer.accept("clip:again", 1_000, 90_000, 30_000));
    assertTrue(offer.accept("clip:again", 1_000, 90_000, 90_999));
    assertFalse(offer.accept("clip:again", 1_000, 90_000, 91_000));
    assertFalse(offer.accept("clip:again", 1_000, 90_000, 92_000));
    // A new copy is offered normally, and copying the same content again on purpose too.
    assertTrue(offer.accept("clip:new", 92_000, 90_000, 92_000));
    offer.forget("clip:again");
    assertTrue(offer.accept("clip:again", 93_000, 90_000, 93_000));
  }

  @Test
  public void screenshotIsOfferedAgainOnTheNextOpening() {
    PasteOffer offer = new PasteOffer();
    assertTrue(offer.accept("shot:again", 10_000, 300_000, 10_000));
    assertTrue(offer.accept("shot:again", 10_000, 300_000, 120_000));
    assertFalse(offer.accept("shot:again", 10_000, 300_000, 310_000));
    assertTrue(offer.accept("shot:next", 310_000, 300_000, 310_000));
  }

  @Test
  public void shownOfferStillReturnsAfterRestartUntilExpiry() {
    PasteOffer beforeRestart = new PasteOffer();
    assertTrue(beforeRestart.accept("clip:shown", 1_000, 90_000, 1_000));
    String encoded = beforeRestart.encode();
    assertFalse(encoded.contains("shown text"));

    PasteOffer afterRestart = new PasteOffer();
    afterRestart.restore(encoded);
    assertTrue(afterRestart.accept("clip:shown", 1_000, 90_000, 30_000));
    assertFalse(afterRestart.accept("clip:shown", 1_000, 90_000, 91_000));
  }

  @Test
  public void oldClipboardContentFirstSeenLateIsAlreadyExpired() {
    PasteOffer offer = new PasteOffer();
    assertFalse(offer.accept("clip:9", 0, 90_000, 600_000));
  }


  @Test
  public void persistedStateSurvivesRestartWithoutStoringContent() {
    String id = PasteOffer.identity("clip", "synthetic copied words");
    assertFalse(id.contains("synthetic"));
    PasteOffer beforeRestart = new PasteOffer();
    assertTrue(beforeRestart.accept(id, 1_000, 90_000, 1_000));
    String encoded = beforeRestart.encode();
    assertFalse(encoded.contains("synthetic"));

    PasteOffer afterRestart = new PasteOffer();
    afterRestart.restore(encoded);
    // Same identity and original expiry: reopening late does not restart the 90 seconds.
    assertTrue(afterRestart.accept(id, 80_000, 90_000, 80_000));
    assertFalse(afterRestart.accept(id, 91_000, 90_000, 91_000));

    PasteOffer afterAnotherRestart = new PasteOffer();
    afterAnotherRestart.restore(afterRestart.encode());
    assertFalse(afterAnotherRestart.accept(id, 92_000, 90_000, 92_000));
    // A genuinely new copy is still offered after the restart.
    assertTrue(afterAnotherRestart.accept("clip:new", 92_000, 90_000, 92_000));
  }

  @Test
  public void consumedContentStaysSuppressedAfterRestart() {
    PasteOffer beforeRestart = new PasteOffer();
    assertTrue(beforeRestart.accept("clip:pasted", 1_000, 90_000, 1_000));
    beforeRestart.consume("clip:pasted");

    PasteOffer afterRestart = new PasteOffer();
    afterRestart.restore(beforeRestart.encode());
    assertFalse(afterRestart.accept("clip:pasted", 2_000, 90_000, 2_000));
  }

  @Test
  public void oldOrUnknownPreexistingClipIsNotTreatedAsFresh() {
    long now = 10_000_000;
    // Android's real copy timestamp wins, even when first seen after an update.
    assertEquals(1_000, PasteOffer.clipEventAt(1_000, 0, false, now));
    PasteOffer offer = new PasteOffer();
    assertFalse(
        offer.accept(
            "clip:old", PasteOffer.clipEventAt(1_000, 0, false, now), 90_000, now));

    // No timestamp and no observed change: unknown age means already expired.
    assertEquals(0, PasteOffer.clipEventAt(0, 0, false, now));
    assertFalse(offer.accept("clip:unknown", PasteOffer.clipEventAt(0, 0, false, now), 90_000, now));

    // A persisted sighting is reused; an observed change or a recent real timestamp is fresh.
    assertEquals(now - 5_000, PasteOffer.clipEventAt(0, now - 5_000, false, now));
    assertEquals(now, PasteOffer.clipEventAt(0, 0, true, now));
    assertEquals(now - 5_000, PasteOffer.clipEventAt(now - 5_000, 0, false, now));
    assertTrue(offer.accept("clip:fresh", now - 5_000, 90_000, now));
  }

  @Test
  public void loneLinkShowsOnlySchemeAndHost() {
    assertEquals(
        "https://github.com/",
        PasteOffer.displayTitle("https://github.com/google-gemini/gemini-api-client"));
    assertEquals(
        "https://github.com/",
        PasteOffer.displayTitle("https://github.com/search?q=teclado#resultados"));
    assertEquals("https://github.com/", PasteOffer.displayTitle("https://github.com"));
    assertEquals("https://github.com/", PasteOffer.displayTitle("https://github.com/"));
    assertEquals(
        "http://www.example.com/",
        PasteOffer.displayTitle("http://www.example.com/una/ruta/larga"));
    assertEquals("www.example.com/", PasteOffer.displayTitle("www.example.com/una/ruta"));
    assertEquals(
        "https://github.com/", PasteOffer.displayTitle("  https://github.com/owner/repo  "));
    assertEquals(
        "https://github.com/", PasteOffer.displayTitle("HTTPS://GitHub.COM/Owner/Repo"));
    assertEquals(
        "https://example.com:8443/",
        PasteOffer.displayTitle("https://user:secret@example.com:8443/ruta"));
    assertEquals("http://localhost:8080/", PasteOffer.displayTitle("http://localhost:8080/app"));
    assertEquals("http://[::1]:8080/", PasteOffer.displayTitle("http://[::1]:8080/app"));
  }

  @Test
  public void ordinaryTextKeepsThePlainPreview() {
    assertEquals("hola", PasteOffer.displayTitle("  hola  "));
    assertEquals("hola qué tal", PasteOffer.displayTitle("hola\n  qué   tal"));
    // A link inside a sentence is not the whole copy, so it is not shortened to its host.
    assertEquals(
        "mira https://github.com/owner/repo",
        PasteOffer.displayTitle("mira https://github.com/owner/repo"));
    assertEquals("github.com/owner/repo", PasteOffer.displayTitle("github.com/owner/repo"));
    assertEquals("http://hola", PasteOffer.displayTitle("http://hola"));
    String longText = "una frase bastante larga que no cabe entera en la franja";
    assertEquals(longText.substring(0, 40), PasteOffer.displayTitle(longText));
    assertNull(PasteOffer.displayTitle(null));
  }
}
