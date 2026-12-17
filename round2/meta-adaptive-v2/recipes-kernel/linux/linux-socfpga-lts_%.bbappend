# Aggregate patch against untouched Altera source. Do not enable meta-adaptive v1 concurrently.
FILESEXTRAPATHS:prepend := "${THISDIR}/files:"
SRC_URI:append = " file://0001-sched-adaptive-v2-choice-trace.patch file://adaptive-v2.cfg"
