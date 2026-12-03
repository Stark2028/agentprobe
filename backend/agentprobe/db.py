import argparse

from .store import Store


def main():
    parser = argparse.ArgumentParser(description="Initialize AgentProbe local storage and seed fixtures.")
    parser.parse_args()
    store = Store()
    store.initialize()
    store.seed()
    store.ready()
    print("AgentProbe database initialized.")


if __name__ == "__main__":
    main()
