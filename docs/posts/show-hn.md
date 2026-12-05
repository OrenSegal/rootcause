<!-- DRAFT. Not posted. -->

Title: Show HN: A benchmark of 168 real CI failures – did the change break the build?

Text:
I mined 168 failed PR runs from 55 Python repos and labelled each: did the change cause it, and which commit? On 117 held-out cases (2,106 graded runs), Opus 5.5 scores 97% balanced accuracy; blaming the head commit scores 47%.
A ladder (free rules, then Haiku, then Opus when a lint flags Haiku) is 10.8x cheaper per solved case and probably 3 to 14 points worse; that gap did not survive my own Holm correction, and the post says so.
Try it with no key: uvx --from git+https://github.com/OrenSegal/rootcause rootcause demo
