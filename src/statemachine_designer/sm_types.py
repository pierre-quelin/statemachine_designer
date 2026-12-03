"""Event and Behavior types for Foundation state machines."""

from .uml2_state_machine import Behavior, Event


class SmBehavior(Behavior):
    def __init__(self, action, check=False, binding='async'):
        self.action = action or ''
        self.check = bool(check)
        self.binding = binding or 'async'

    def __str__(self):
        result = self.action
        if self.check:
            if result:
                result += ' ^check'
            else:
                result = '^check'
        return result


class SmEvent(Event):
    def __init__(self, event):
        self.event = event or ''

    def id(self):
        return self.event if self.event else 'check'

    def __str__(self):
        return self.event


class SmTimeEvent(Event):
    def __init__(self, name):
        self.name = name

    def id(self):
        return self.name

    def __str__(self):
        return 'after(%s)' % self.name
