// SPDX-License-Identifier: GPL-3.0-only
package hu.keyboard.proof;

import static org.junit.Assert.*;

import java.util.List;
import org.junit.Test;

public final class IosKeyboardFeaturesTest {
  @Test
  public void substitutionsStartEmptyAndRoundTrip() {
    assertTrue(IosKeyboardFeatures.parseSubstitutions("").isEmpty());
    assertTrue(IosKeyboardFeatures.parseSubstitutions(null).isEmpty());
    assertNull(IosKeyboardFeatures.expansion("", "micorreo"));

    String encoded =
        IosKeyboardFeatures.encodeSubstitutions(
            List.of(
                new IosKeyboardFeatures.Substitution("micorreo", "yo@ejemplo.es"),
                new IosKeyboardFeatures.Substitution("gracias", "Muchas gracias\tde verdad")));
    List<IosKeyboardFeatures.Substitution> parsed =
        IosKeyboardFeatures.parseSubstitutions(encoded);
    assertEquals(2, parsed.size());
    assertEquals("yo@ejemplo.es", IosKeyboardFeatures.expansion(encoded, "micorreo"));
    assertEquals("Muchas gracias\tde verdad", IosKeyboardFeatures.expansion(encoded, "gracias"));
  }

  @Test
  public void substitutionKeepsTypedCapitalisation() {
    String encoded =
        IosKeyboardFeatures.encodeSubstitutions(
            List.of(new IosKeyboardFeatures.Substitution("omw", "on my way")));
    assertEquals("on my way", IosKeyboardFeatures.expansion(encoded, "omw"));
    assertEquals("On my way", IosKeyboardFeatures.expansion(encoded, "Omw"));
    assertEquals("ON MY WAY", IosKeyboardFeatures.expansion(encoded, "OMW"));
    assertNull(IosKeyboardFeatures.expansion(encoded, "om"));
  }

  @Test
  public void invalidSubstitutionsAreRejected() {
    assertFalse(IosKeyboardFeatures.validShortcut("con espacio"));
    assertFalse(IosKeyboardFeatures.validShortcut(""));
    assertFalse(IosKeyboardFeatures.validPhrase("  "));
    assertTrue(IosKeyboardFeatures.validShortcut("micorreo"));
    String encoded =
        IosKeyboardFeatures.encodeSubstitutions(
            List.of(
                new IosKeyboardFeatures.Substitution("con espacio", "no"),
                new IosKeyboardFeatures.Substitution("vale", "de acuerdo")));
    assertEquals(1, IosKeyboardFeatures.parseSubstitutions(encoded).size());
  }

  @Test
  public void mathOffersTheResult() {
    assertEquals("= 5", IosKeyboardFeatures.mathSuggestion("2+3", false));
    assertEquals("5", IosKeyboardFeatures.mathSuggestion("2+3=", false));
    assertEquals("= 14", IosKeyboardFeatures.mathSuggestion("cuanto es 2+3*4", false));
    assertEquals("= 20", IosKeyboardFeatures.mathSuggestion("(2+3)*4", false));
    assertEquals("= 2,5", IosKeyboardFeatures.mathSuggestion("5/2", true));
    assertEquals("= 4", IosKeyboardFeatures.mathSuggestion("1,5+2,5", true));
    assertEquals("= 1001", IosKeyboardFeatures.mathSuggestion("1.000+1", true));
    assertEquals("= 50", IosKeyboardFeatures.mathSuggestion("200*25%", false));
    assertEquals("= -1", IosKeyboardFeatures.mathSuggestion("2-3", false));
  }

  @Test
  public void mathIgnoresOrdinaryText() {
    assertNull(IosKeyboardFeatures.mathSuggestion("hola", false));
    assertNull(IosKeyboardFeatures.mathSuggestion("tengo 5", false));
    assertNull(IosKeyboardFeatures.mathSuggestion("2027-01-02", false));
    assertNull(IosKeyboardFeatures.mathSuggestion("queda el 2027-01-02", false));
    assertNull(IosKeyboardFeatures.mathSuggestion("queda el 02/01/2027", false));
    assertNull(IosKeyboardFeatures.mathSuggestion("2/0", false));
    assertNull(IosKeyboardFeatures.mathSuggestion("2+", false));
    assertNull(IosKeyboardFeatures.mathSuggestion("", false));
    assertNull(IosKeyboardFeatures.mathSuggestion(null, false));
  }

  @Test
  public void oneHandNarrowsToTheChosenSide() {
    assertEquals(1f, IosKeyboardFeatures.oneHandScale("off"), 0.001f);
    assertEquals(0f, IosKeyboardFeatures.oneHandOffset("off", 1000), 0.001f);
    assertEquals(0.82f, IosKeyboardFeatures.oneHandScale("left"), 0.001f);
    assertEquals(0f, IosKeyboardFeatures.oneHandOffset("left", 1000), 0.001f);
    assertEquals(180f, IosKeyboardFeatures.oneHandOffset("right", 1000), 0.001f);
    assertEquals(1f, IosKeyboardFeatures.oneHandScale("sideways"), 0.001f);
  }
}
