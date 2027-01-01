// SPDX-License-Identifier: GPL-3.0-only
package hu.keyboard.proof;

import static org.junit.Assert.*;

import org.junit.Test;

public final class PasteOfferTest {
  @Test
  public void reopeningDoesNotRestartTheLifetime() {
    PasteOffer offer = new PasteOffer();
    assertTrue(offer.accept("clip:1", 1_000, 90_000, 1_000));
    // Closing and reopening sees the same clipboard content again; the window must not restart.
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
  public void oldClipboardContentFirstSeenLateIsAlreadyExpired() {
    PasteOffer offer = new PasteOffer();
    assertFalse(offer.accept("clip:9", 0, 90_000, 600_000));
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
