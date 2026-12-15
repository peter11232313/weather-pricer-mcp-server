# ADR 0003: where the city value is taken

Status: accepted.

## Context

Contracts settle on a named settlement station, Heathrow for London. The nearest grid cell is
not the settlement station: near the coast its value mixes land and sea.

## Decision

Interpolate the four surrounding ERA5 cells to the coordinates of the airport.
