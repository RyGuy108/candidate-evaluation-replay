# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Stack

C++20 replay core and SQLite event store, a local FastAPI adapter, and a Next.js/TypeScript reviewer interface. This follows the stack proposed in the project guide.

## Users

Recruiters and hiring reviewers inspecting how a candidate's demonstrated work was evaluated for a role.

## Product Purpose

Preserve the evidence, criterion findings, and human changes behind an evaluation so a reviewer can reconstruct any recorded point in its history.

## Operating Context

The initial version is a local demonstration using labelled synthetic candidates and source links. It does not process Debut candidate data or connect to Debut's production system.

## Capabilities and Constraints

- Evidence citations must refer to evidence already in the candidate's event history.
- Replay uses recorded events and makes no model calls.
- Reviewer changes append events and retain the original finding.
- Missing evidence remains unknown or needs review; no automatic hiring rejection.
- Candidate data and public deployment are outside this prototype's scope.

## Evidence on Hand

Synthetic candidate and job events in `sample/events.json`. Their `example.com` URLs are illustrative, not live repositories.

## Product Principles

1. Show the source of each conclusion.
2. Keep earlier assessments and reviewer changes visible.
3. Make uncertainty explicit.
4. Keep hiring decisions with people.
