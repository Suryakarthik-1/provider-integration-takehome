Subject: Ticket 5823 — overnight registry checks and billing

Hi Sorrel Capital team,

Some of your overnight checks failed because our service could not read one of the registry response formats. Other checks failed while registry data was temporarily unavailable. Our billing bug charged for some of those failed attempts, and retries of those failed checks added more charges.

We updated the service to handle the response format and charge only for successful checks. Friday's batch had 44 booked charges, including 35 failed attempts. We’ll reverse INR 210.00 for Friday and INR 30.00 for Thursday.

You can keep your current batch schedule. Please reuse the same `X-Submission-Id` and request body when retrying a check. For temporary errors, wait longer between attempts and stop after a small number of retries. If the errors continue, please send us the submission IDs so we can trace them.

Thanks for reporting this.
