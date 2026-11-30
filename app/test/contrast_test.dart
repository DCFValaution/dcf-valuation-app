/// Text that has to be readable, measured rather than eyeballed.
///
/// THE BUG THIS EXISTS FOR
/// -----------------------
/// The Undo on an undo bar was almost invisible in dark mode. Nobody had
/// chosen that colour: `SnackBarAction` falls back to the scheme's
/// `inversePrimary`, and the bar is dark in BOTH themes, so the fallback
/// was dark blue on dark grey - 2.83:1 in dark and 2.79:1 in light,
/// below AA's 4.5 and below even the 3.0 allowed for large text.
///
/// It reached production because a default is invisible in review: there
/// is no line to read, and every test that pressed Undo found the button
/// by its text, which works at any contrast. So these assert the ratio.
library;

import 'dart:math' as math;

import 'package:dcf_app/theme.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

/// WCAG 2.1 relative luminance.
double _luminance(Color c) {
  double channel(double v) {
    final s = v;
    return s <= 0.03928
        ? s / 12.92
        : math.pow((s + 0.055) / 1.055, 2.4) as double;
  }

  return 0.2126 * channel(c.r) + 0.7152 * channel(c.g) + 0.0722 * channel(c.b);
}

/// WCAG 2.1 contrast ratio, 1.0 (identical) to 21.0 (black on white).
double contrast(Color a, Color b) {
  final la = _luminance(a);
  final lb = _luminance(b);
  final hi = math.max(la, lb);
  final lo = math.min(la, lb);
  return (hi + 0.05) / (lo + 0.05);
}

/// AA for text below 18.66px bold / 24px regular, which is every label
/// on a snackbar.
const double kAaNormal = 4.5;

void main() {
  group('the undo bar', () {
    for (final (name, theme) in [
      ('light', buildLightTheme()),
      ('dark', buildDarkTheme()),
    ]) {
      test('its action is legible against the bar in $name', () {
        final bar = theme.snackBarTheme;
        final background = bar.backgroundColor;
        final action = bar.actionTextColor;

        expect(background, isNotNull);
        expect(action, isNotNull,
            reason: 'leaving it unset falls back to inversePrimary, which '
                'is the colour that shipped unreadable');

        final ratio = contrast(action!, background!);
        expect(ratio, greaterThanOrEqualTo(kAaNormal),
            reason: 'Undo on the bar measured $ratio:1 in $name, and AA '
                'asks for $kAaNormal:1');
      });

      test('its message is legible against the bar in $name', () {
        final bar = theme.snackBarTheme;
        final text = bar.contentTextStyle?.color;
        expect(text, isNotNull);

        final ratio = contrast(text!, bar.backgroundColor!);
        expect(ratio, greaterThanOrEqualTo(kAaNormal),
            reason: 'the sentence saying what was removed, at $ratio:1');
      });
    }

    test('the ratio calculation is right, checked against known pairs', () {
      // Without this the two tests above pass whatever the formula does.
      expect(contrast(const Color(0xFF000000), const Color(0xFFFFFFFF)),
          closeTo(21.0, 0.01));
      expect(contrast(const Color(0xFFFFFFFF), const Color(0xFFFFFFFF)),
          closeTo(1.0, 0.01));
      // The colour that shipped, on the bar it shipped against.
      expect(contrast(const Color(0xFF3A5BD9), const Color(0xFF1B212C)),
          closeTo(2.83, 0.05));
    });
  });
}
