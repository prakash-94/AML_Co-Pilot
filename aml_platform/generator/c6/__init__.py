"""Declarative scenario templates for the c6 profile (stage 6C-2 step 4, D-144 and D-149).

A template is a data file: who takes part, what happens step by step, and what evidence it should leave in the
data. This package holds the controlled vocabulary the templates are written in (`vocabulary`), the interpreter
that turns a template into banking activity (`interpreter`), the evaluation-only signature of a template
(`signature`) and the capacity worksheet (`capacity`). The development templates are in `templates_dev/`.

Nothing here knows a detection rule, a threshold or an answer. The template identifier and the signature are
evaluation-only: they go into the answer-key table `scenario_template` and nowhere else.
"""
