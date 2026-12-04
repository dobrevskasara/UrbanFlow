from django import template

from core.timeago import time_ago

register = template.Library()


@register.filter
def ago(value):
    return time_ago(value)