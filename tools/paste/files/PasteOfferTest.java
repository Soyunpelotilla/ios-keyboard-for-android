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
}
