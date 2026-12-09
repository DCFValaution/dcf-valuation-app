"""
The name a sentence can use.

A peer note reading "Compared with companies much smaller than Apple Inc.:
it is far larger than others in its industry." tells a reader they are
being spoken to by a database. The note now reads "Apple is far larger
than others in its industry, so it is compared with much smaller
companies." - which needs the registered name turned into the spoken one.

Run with:  python -m pytest test_short_name.py -v
"""

import pytest

from relative import short_name


class TestTheLegalTailComesOff:

    @pytest.mark.parametrize("full, expected", [
        ("Apple Inc.", "Apple"),
        ("Microsoft Corporation", "Microsoft"),
        ("Linde plc", "Linde"),
        ("Palo Alto Networks, Inc.", "Palo Alto Networks"),
        ("Fortinet, Inc.", "Fortinet"),
        ("Verizon Communications Inc.", "Verizon Communications"),
        ("Ford Motor Company", "Ford Motor"),
        ("Visa Inc.", "Visa"),
    ])
    def test_a_real_name_loses_only_its_tail(self, full, expected):
        assert short_name(full) == expected

    def test_two_tails_both_come_off(self):
        """"& Co." then "Chase" - the loop runs until nothing more matches."""
        assert short_name("JPMorgan Chase & Co.") == "JPMorgan Chase"

    def test_every_spelling_of_the_same_tail_comes_off(self):
        """A suffix is matched as a whole last word, never a substring.

        So "Corp" cannot match inside "Corporation", and the three
        spellings a provider might serve all reach the same name.
        """
        assert short_name("Microsoft Corporation") == "Microsoft"
        assert short_name("Microsoft Corp") == "Microsoft"
        assert short_name("Microsoft Corp.") == "Microsoft"

    def test_a_comma_left_on_the_tail_does_not_hide_it(self):
        """"Apple Inc," - the comma a provider leaves where a dot belongs.

        Without stripping it the last word is "inc," which matches nothing,
        and the note names the company "Apple Inc,".
        """
        assert short_name("Apple Inc,") == "Apple"


class TestTheArticle:

    def test_the_article_goes_with_the_tail_that_justified_it(self):
        """"The Coca-Cola Company" -> "Coca-Cola", not "The Coca-Cola".

        The article is there because of the tail. Once "Company" is gone
        it reads as a stray word: no one says "The Coca-Cola".
        """
        assert short_name("The Coca-Cola Company") == "Coca-Cola"

    def test_a_name_that_is_only_an_article_and_a_word_keeps_its_shape(self):
        """Nothing to strip, so nothing is stripped."""
        assert short_name("The Trade Desk") == "Trade Desk"


class TestWhatItRefusesToDo:

    def test_no_nickname_is_invented(self):
        """INVENTING A NICKNAME IS A DIFFERENT AND MUCH WORSE BUSINESS.

        "International Business Machines Corporation" becomes
        "International Business Machines". It does not become "IBM",
        because a lookup table of informal names is a thing that goes
        wrong quietly and in public.
        """
        assert (short_name("International Business Machines Corporation")
                == "International Business Machines")

    def test_a_tail_in_the_middle_of_a_name_is_left_alone(self):
        """Only the END of the name is a legal tail.

        "Group 1 Automotive" is not "1 Automotive"; "Inc" there would be
        part of the name, not a suffix.
        """
        assert short_name("Group 1 Automotive, Inc.") == "Group 1 Automotive"

    def test_a_kept_last_word_keeps_its_own_punctuation(self):
        """THE DOT IN AN ABBREVIATION IS PART OF THE NAME.

        "S.p.A." and "S.A.B." are not in the suffix list, so those names
        keep their last word - and must keep the dot that ends it.
        Normalising the whole string before matching used to shave it off
        and print "Enel S.p.A" at the reader.
        """
        assert short_name("Enel S.p.A.") == "Enel S.p.A."
        assert short_name("Grupo Televisa, S.A.B.") == "Grupo Televisa, S.A.B."

    def test_a_single_word_name_is_never_emptied(self):
        """A company literally called "Holdings" would otherwise vanish.

        The loop stops while a space remains, so one word is always safe -
        a note naming a company must never name nothing.
        """
        assert short_name("Holdings") == "Holdings"
        assert short_name("Inc") == "Inc"
        assert short_name("Inc.") == "Inc."

    @pytest.mark.parametrize("given", ["", "   ", None])
    def test_nothing_in_nothing_out(self, given):
        assert short_name(given) == ""
