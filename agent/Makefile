IMAGE ?= mrgr-agent
TEST_IMAGE ?= mrgr-agent-test
LIB_IMAGE ?= mrgr_lib

.PHONY: lib
lib:
	docker build -t $(LIB_IMAGE) ../_lib

.PHONY: build
build: lib
	docker build -t $(IMAGE) .

.PHONY: test-build
test-build: lib
	docker build -t $(TEST_IMAGE) .

.PHONY: run
run:
	docker run --rm -it \
		-v ~/.claude:/home/mrgr/.claude \
		-v ~/.pi:/home/mrgr/.pi \
		-v ~/.mrgr/extensions:/home/mrgr/.mrgr/extensions \
		-v /repositories:/repositories \
		$(IMAGE)
