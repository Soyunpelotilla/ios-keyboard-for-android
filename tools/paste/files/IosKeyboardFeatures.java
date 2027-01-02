// SPDX-License-Identifier: GPL-3.0-only
package hu.keyboard.proof;

import java.util.ArrayList;
import java.util.List;
import java.util.Locale;

/**
 * Fork change 11 helpers: user text substitutions (empty by default, stored
 * only on this phone), simple math results for the suggestion strip and the
 * one-handed keyboard geometry. Pure logic, no Android types, so it is unit
 * tested directly.
 */
final class IosKeyboardFeatures {
  private IosKeyboardFeatures() {}

  record Substitution(String shortcut, String phrase) {}

  static final int MAX_SUBSTITUTIONS = 200;
  static final int MAX_SHORTCUT = 32;
  static final int MAX_PHRASE = 500;

  /** A shortcut is one token: no spaces, so a word boundary can trigger it. */
  static boolean validShortcut(String value) {
    if (value == null) return false;
    String shortcut = value.trim();
    if (shortcut.isEmpty() || shortcut.length() > MAX_SHORTCUT) return false;
    for (int i = 0; i < shortcut.length(); i++) {
      char c = shortcut.charAt(i);
      if (Character.isWhitespace(c) || c == '\t' || c == '\n') return false;
    }
    return true;
  }

  static boolean validPhrase(String value) {
    return value != null && !value.trim().isEmpty() && value.length() <= MAX_PHRASE;
  }

  static List<Substitution> parseSubstitutions(String encoded) {
    List<Substitution> result = new ArrayList<>();
    if (encoded == null || encoded.isEmpty()) return result;
    for (String line : encoded.split("\n", -1)) {
      int tab = line.indexOf('\t');
      if (tab <= 0) continue;
      String shortcut = unescape(line.substring(0, tab)).trim();
      String phrase = unescape(line.substring(tab + 1));
      if (!validShortcut(shortcut) || !validPhrase(phrase)) continue;
      boolean duplicate = false;
      for (Substitution existing : result)
        duplicate |= existing.shortcut().equalsIgnoreCase(shortcut);
      if (!duplicate && result.size() < MAX_SUBSTITUTIONS)
        result.add(new Substitution(shortcut, phrase));
    }
    return result;
  }

  static String encodeSubstitutions(List<Substitution> substitutions) {
    StringBuilder out = new StringBuilder();
    if (substitutions != null)
      for (Substitution item : substitutions) {
        if (item == null || !validShortcut(item.shortcut()) || !validPhrase(item.phrase()))
          continue;
        if (out.length() > 0) out.append('\n');
        out.append(escape(item.shortcut().trim())).append('\t').append(escape(item.phrase()));
        if (out.length() > 64_000) break;
      }
    return out.toString();
  }

  /** The phrase for a typed shortcut, keeping its capitalisation, or null. */
  static String expansion(String encoded, String typed) {
    if (typed == null || typed.isEmpty()) return null;
    for (Substitution item : parseSubstitutions(encoded))
      if (item.shortcut().equalsIgnoreCase(typed)) return matchCase(typed, item.phrase());
    return null;
  }

  private static String escape(String value) {
    return value.replace("\\", "\\\\").replace("\t", "\\t").replace("\n", "\\n").replace("\r", "\\r");
  }

  private static String unescape(String value) {
    StringBuilder out = new StringBuilder();
    for (int i = 0; i < value.length(); i++) {
      char c = value.charAt(i);
      if (c == '\\' && i + 1 < value.length()) {
        char next = value.charAt(++i);
        out.append(next == 't' ? '\t' : next == 'n' ? '\n' : next == 'r' ? '\r' : next);
      } else out.append(c);
    }
    return out.toString();
  }

  private static String matchCase(String typed, String phrase) {
    if (phrase.isEmpty()) return phrase;
    if (typed.length() > 1 && typed.equals(typed.toUpperCase(Locale.ROOT)))
      return phrase.toUpperCase(Locale.ROOT);
    if (Character.isUpperCase(typed.charAt(0)))
      return phrase.substring(0, 1).toUpperCase(Locale.ROOT) + phrase.substring(1);
    return phrase;
  }

  /** One-handed width: the board keeps its height and narrows to one side. */
  static float oneHandScale(String mode) {
    return "left".equals(mode) || "right".equals(mode) ? 0.82f : 1f;
  }

  static float oneHandOffset(String mode, float width) {
    return "right".equals(mode) ? width * (1f - oneHandScale(mode)) : 0f;
  }

  /**
   * The strip offer for a simple trailing calculation: "= 5" after "2+3", or
   * just "5" after "2+3=". Null when the text does not end in a calculation.
   * Nothing is stored; the result is derived from the field being typed in.
   */
  static String mathSuggestion(String before, boolean decimalComma) {
    if (before == null) return null;
    String text = before;
    int end = text.length();
    while (end > 0 && text.charAt(end - 1) == ' ') end--;
    boolean equals = end > 0 && text.charAt(end - 1) == '=';
    if (equals) {
      end--;
      while (end > 0 && text.charAt(end - 1) == ' ') end--;
    }
    if (end == 0) return null;
    // A trailing date is ordinary text, not a subtraction. Check it before
    // scanning suffixes, or "2027-01-02" would offer the tail "01-02".
    if (text.substring(0, end).matches("(?s).*(?:^|[\\s(])\\d{4}-\\d{2}-\\d{2}")
        || text.substring(0, end).matches("(?s).*(?:^|[\\s(])\\d{2}[-/]\\d{2}[-/]\\d{4}"))
      return null;
    int floor = Math.max(0, end - 48);
    for (int start = floor; start < end; start++) {
      char first = text.charAt(start);
      if (!Character.isDigit(first) && first != '(' && first != '-') continue;
      if (start > 0) {
        char previous = text.charAt(start - 1);
        // Not the tail of a word, address or longer number.
        if (Character.isLetterOrDigit(previous) || previous == '@' || previous == '_'
            || previous == '.' || previous == ',') continue;
      }
      String expression = text.substring(start, end).trim();
      Double value = evaluate(expression, decimalComma);
      if (value == null) continue;
      String formatted = format(value, decimalComma);
      return formatted == null ? null : equals ? formatted : "= " + formatted;
    }
    return null;
  }

  private static String format(double value, boolean decimalComma) {
    if (!Double.isFinite(value) || Math.abs(value) >= 1e15) return null;
    String out;
    if (Math.abs(value - Math.rint(value)) < 1e-9) out = Long.toString(Math.round(value));
    else {
      out = String.format(Locale.ROOT, "%.10f", value);
      out = out.replaceAll("0+$", "").replaceAll("\\.$", "");
      if (out.equals("-0")) out = "0";
    }
    return decimalComma ? out.replace('.', ',') : out;
  }

  private static Double evaluate(String expression, boolean decimalComma) {
    if (expression.length() < 3 || expression.length() > 48) return null;
    // A date is not a subtraction the user asked to solve.
    if (expression.matches("\\d{4}-\\d{2}-\\d{2}")) return null;
    String cleaned = expression.replace(" ", "").replace('×', '*').replace('x', '*')
        .replace('X', '*').replace('÷', '/');
    for (int i = 0; i < cleaned.length(); i++) {
      char c = cleaned.charAt(i);
      if (!Character.isDigit(c) && ".,+-*/()%".indexOf(c) < 0) return null;
    }
    Parser parser = new Parser(cleaned, decimalComma);
    double value = parser.expression();
    if (parser.failed || parser.pos != cleaned.length() || !parser.binary) return null;
    return Double.isFinite(value) ? value : null;
  }

  private static final class Parser {
    private final String text;
    private final boolean decimalComma;
    private int pos;
    private boolean failed, binary;

    Parser(String text, boolean decimalComma) {
      this.text = text;
      this.decimalComma = decimalComma;
    }

    double expression() {
      double value = term();
      while (!failed && pos < text.length() && (text.charAt(pos) == '+' || text.charAt(pos) == '-')) {
        char op = text.charAt(pos++);
        binary = true;
        double right = term();
        value = op == '+' ? value + right : value - right;
      }
      return value;
    }

    private double term() {
      double value = factor();
      while (!failed && pos < text.length() && (text.charAt(pos) == '*' || text.charAt(pos) == '/')) {
        char op = text.charAt(pos++);
        binary = true;
        double right = factor();
        if (op == '/' && right == 0) {
          failed = true;
          return 0;
        }
        value = op == '*' ? value * right : value / right;
      }
      return value;
    }

    private double factor() {
      if (pos >= text.length()) {
        failed = true;
        return 0;
      }
      char c = text.charAt(pos);
      double value;
      if (c == '+' || c == '-') {
        pos++;
        value = factor();
        if (c == '-') value = -value;
      } else if (c == '(') {
        pos++;
        value = expression();
        if (pos >= text.length() || text.charAt(pos) != ')') {
          failed = true;
          return 0;
        }
        pos++;
      } else value = number();
      while (!failed && pos < text.length() && text.charAt(pos) == '%') {
        pos++;
        value /= 100;
      }
      return value;
    }

    private double number() {
      int start = pos;
      while (pos < text.length()
          && (Character.isDigit(text.charAt(pos)) || text.charAt(pos) == '.' || text.charAt(pos) == ','))
        pos++;
      if (start == pos) {
        failed = true;
        return 0;
      }
      String token = text.substring(start, pos);
      String normalized = normalizeNumber(token);
      if (normalized == null) {
        failed = true;
        return 0;
      }
      try {
        return Double.parseDouble(normalized);
      } catch (NumberFormatException ex) {
        failed = true;
        return 0;
      }
    }

    private String normalizeNumber(String token) {
      if (token.startsWith(".") || token.startsWith(",")
          || token.endsWith(".") || token.endsWith(",")) return null;
      long dots = token.chars().filter(c -> c == '.').count();
      long commas = token.chars().filter(c -> c == ',').count();
      if (dots > 0 && commas > 0) {
        // The last separator is the decimal one; the other groups thousands.
        int decimal = Math.max(token.lastIndexOf('.'), token.lastIndexOf(','));
        String whole = token.substring(0, decimal).replace(".", "").replace(",", "");
        String fraction = token.substring(decimal + 1);
        return whole.isEmpty() || fraction.isEmpty() ? null : whole + "." + fraction;
      }
      if (dots > 1 || commas > 1) {
        // Repeated separators only make sense as thousands groups.
        String[] groups = token.split(dots > 1 ? "\\." : ",");
        for (int i = 1; i < groups.length; i++) if (groups[i].length() != 3) return null;
        return String.join("", groups);
      }
      if (dots == 1 || commas == 1) {
        String[] parts = token.split(dots == 1 ? "\\." : ",");
        boolean thousandsSeparator = (dots == 1) == decimalComma;
        if (thousandsSeparator && parts[1].length() == 3 && parts[0].length() <= 3)
          return parts[0] + parts[1];
        return parts[0] + "." + parts[1];
      }
      return token.length() > 15 ? null : token;
    }
  }
}
