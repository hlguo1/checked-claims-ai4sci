.PHONY: all clean

all: main.pdf

main.pdf: main.tex references.bib figure1.pdf iclr2027_conference.sty iclr2027_conference.bst
	latexmk -pdf -bibtex -interaction=nonstopmode main.tex

figure1.pdf: ../data/summary_results.json ../code/make_figure.py
	python3 ../code/make_figure.py

clean:
	latexmk -C main.tex
