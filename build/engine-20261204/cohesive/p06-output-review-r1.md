# Prompt06 output allowance review r1

Independent reviewer /root/p06_output_review; actual gpt-6.1-sol. Token/cache usage unknown. Routing retained in p06-output-review-routing.json and advisory only.

P2: allowance growth scanned current calls only. On a same-key retry an older length-terminated call moves to composition.refusals; a later non-length invalid response could therefore shrink the default back to 1024. Coordinator fixed the scan to include retained refusals and added length -> non-length invalid -> same-key -> refreshed-key regression.

Other scoped checks passed: historical calls without output_limit derive it from completion_tokens; explicit reply_tokens remains authoritative; resident capacity and remaining operation deadline still gate larger replies before dispatch. Initial focused check p06-truncated-reply-03f2a82f.json passed 38 tests on its bound source before this history fix.
