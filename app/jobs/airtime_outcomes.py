"""💳 Credit outcomes — carry the prepaid-credit ledger's results to the directory line. Every ~5 min.

A colleague's credit request on the directory line lives twice: as a RapidPro ticket and as a
request in the ledger (the Frappe app on the employer-side site). The ledger's handset dials, the
carrier's SMS completes or declines, a guard may reject, the hourly job may age a dial to
Unconfirmed. This job asks the ledger which of those outcomes the requester has not heard yet and,
for each: a note on the ticket (amount, line, the balance after, the reason), the ticket closed when
it is a credit ticket and the matter is settled, the requester told in their language, the operator
told of a failure. Then the ledger is told the status was carried, so it is reported once — and
again only if it changes (Unconfirmed, then Completed by hand).

Quiet when the feature is not configured (`AIRTIME_SITE_URL` empty) and when the ledger is
unreachable: the next run retries, and a network blip every five minutes must not mail the
operator. Loud exit (OnFailure= mails the operator) only on an unexpected error.

Run: /opt/iiab/ai-gateway/.venv/bin/python -m app.jobs.airtime_outcomes
"""

from loguru import logger


def main() -> None:
    from app.graph.tools import airtime, ict_requests

    if not airtime.enabled():
        logger.debug("Credit outcomes: ledger not configured")
        return
    done = ict_requests.report_outcomes()
    if done:
        logger.info(f"Credit outcomes: {', '.join(done)}")
    else:
        logger.debug("Credit outcomes: nothing new")


if __name__ == "__main__":
    main()
