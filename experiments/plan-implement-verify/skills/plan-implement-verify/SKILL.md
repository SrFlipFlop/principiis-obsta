---
name: plan-implement-verify
description: Work through a development request as a short plan of small, checkable units, implement and check them one at a time, then check the integrated result and report honestly what was verified. Use for building features, changing existing code or fixing bugs.
---

# Plan, implement, verify

Follow these steps for the current request. Keep the overhead proportionate: a small request may be a single unit.

## 1. Understand the request

- Read the whole request and the project as it is now: its files, notes and any instructions it contains. Work only from the requirements you have been given so far.
- For an existing application, find the public behavior the request affects (pages, endpoints, commands, data) and the modules that implement it.
- For a bug report, reproduce the reported symptom first and keep the evidence (a failing command, request or test). If you cannot reproduce it, say so and say what you tried before choosing a fix.

## 2. Plan

- Split the request into a short, ordered list of units. Each unit is a piece of behavior a user could observe.
- Give each unit a completion check you can run yourself with ordinary tools: a test, a build, a command-line or HTTP request, or a scripted browser step.
- Order units so each one builds on behavior that already works.
- Write the plan down briefly in your working notes before you start coding.

## 3. Implement and check one unit at a time

- Implement one unit, then run its check.
- If the check fails, find the cause before moving on: read the error, narrow it down, and fix the cause rather than the symptom. Do not weaken or delete a check to make it pass.
- Keep the project runnable after each unit.
- If you learn something that changes the plan, update the plan and continue.

## 4. Check the integrated result

- When all units are done, run the application the way its users would and check the current request end to end.
- Recheck behavior from earlier requests that your changes could affect, so nothing that used to work is broken.
- Run the project's whole test suite if it has one.

## 5. Report

End with a short report:

- what you built or changed;
- which checks you ran and their results;
- what failed or could not be checked, and why.

Report only what your checks showed. Tests you wrote yourself show what you checked, not that every requirement is met; do not claim more than they show.
