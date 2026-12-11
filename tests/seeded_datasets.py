"""Expected catalog after seeding an empty development database."""

UVL_DATASETS = {
    "Sample dataset 1": "10.1234/dataset1",
    "Sample dataset 2": "10.1234/dataset2",
    "Sample dataset 3": "10.1234/dataset3",
    "Sample dataset 4": "10.1234/dataset4",
}
BACH_TITLE = "J. S. Bach — Selected Keyboard Works (BWV 846 & BWV Anh. 114)"
MOZART_TITLE = "W. A. Mozart — Classical Chamber & Theme Collection (K. 525 & K. 265)"
BEETHOVEN_TITLE = "L. van Beethoven — Iconic Themes (Op. 125 & WoO 59)"
MUSICXML_DATASETS = {
    BACH_TITLE: "10.5072/classical.bach.1",
    MOZART_TITLE: "10.5072/classical.mozart.2",
    BEETHOVEN_TITLE: "10.5072/classical.beethoven.3",
}
SEEDED_DATASETS = MUSICXML_DATASETS | UVL_DATASETS
DATASETS_BY_OWNER = {
    "user1@example.com": ("Sample dataset 1", "Sample dataset 3", BACH_TITLE, BEETHOVEN_TITLE),
    "user2@example.com": ("Sample dataset 2", "Sample dataset 4", MOZART_TITLE),
}
