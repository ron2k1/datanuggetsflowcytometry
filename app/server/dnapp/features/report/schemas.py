"""The request body of POST /runs/{rid}/reports: an optional title and the comparisons, each A
(one or more clusters) against B (clusters, or "rest": every cluster not in A). The lists are
bounded here, before any work: a side holds at most the k cap's clusters, a report at most the
largest comparisons cap. The router checks the counts against this server's cap and the cluster
numbers against the run."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictInt

from dnapp.core.config import LOCAL_CAPS, TRIAL_CAPS

# StrictInt: a cluster is a whole number, never true or 2.0
Side = Annotated[list[StrictInt], Field(max_length=TRIAL_CAPS.k_max)]


class Comparison(BaseModel):
    model_config = ConfigDict(extra="forbid")
    a: Side
    b: Side | Literal["rest"]


class ReportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str | None = None
    comparisons: Annotated[
        list[Comparison],
        Field(max_length=max(TRIAL_CAPS.report_comparisons_max, LOCAL_CAPS.report_comparisons_max)),
    ]
