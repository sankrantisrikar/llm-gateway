"""Small tools shared by the tests."""

import contextlib

from gateway.core import Gateway, now
from gateway.request import Request, check_body
from sim.model import MockModel


def body(question="hello", **fields):
    return {"model": "auto", "messages": [{"role": "user", "content": question}], **fields}


def request(question="hello", tenant="alder", patience=2.0, **fields):
    return Request(tenant, check_body(body(question, **fields)), now() + patience)


def two_models(slots=2, **options):
    """A slower, better model and a faster one behind it."""
    large = MockModel("large", slots)
    small = MockModel("small", slots, first_token=0.05, per_token=0.004)
    gateway = Gateway([(large, slots), (small, slots)], {"auto": ["large", "small"]}, **options)
    return gateway, large, small


def one_model(slots=2, **options):
    large = MockModel("large", slots)
    return Gateway([(large, slots)], {"auto": ["large"]}, **options), large


async def read(gateway, asked):
    """The whole answer: its text, provider and source."""
    async with gateway.ask(asked) as answer, contextlib.aclosing(answer.chunks()) as chunks:
        text = "".join([chunk.text async for chunk in chunks])
    return text, answer.flight.provider, answer.source
