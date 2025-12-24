import datetime

from django.urls import reverse
from django.dispatch import receiver
from django.db.models.signals import pre_delete
from django.http import JsonResponse
from django import forms
from django.db import models

from modelcluster.fields import ParentalKey, ParentalManyToManyField
from modelcluster.contrib.taggit import ClusterTaggableManager
from taggit.models import TaggedItemBase

from wagtail.search import index
from wagtail.models import Page, Orderable
from wagtail.fields import RichTextField
from wagtail.admin.panels import (FieldPanel, MultiFieldPanel, InlinePanel,
                                  ObjectList, TabbedInterface)
from wagtail.snippets.models import register_snippet
from wagtail.documents import get_document_model
from wagtail.signals import page_published
from wagtail.contrib.frontend_cache.utils import PurgeBatch
from wagtail.contrib.routable_page.models import RoutablePageMixin, path, re_path

from http import HTTPMethod


@register_snippet
class Author(models.Model):
    name = models.CharField(max_length=255)
    author_image = models.ForeignKey(
        'wagtailimages.Image', null=True, blank=True,
        on_delete=models.SET_NULL, related_name='+'
    )
    
    panels = ["name", "author_image"]
    
    def __str__(self):
        return self.name
    
    class Meta:
        verbose_name_plural = 'Authors'

class InfoIndexPage(RoutablePageMixin, Page):
    allowed_http_methods = [HTTPMethod.GET, HTTPMethod.OPTIONS]
    intro = RichTextField(blank=True)
    content_panels = Page.content_panels + ["intro"]
    # page models which are allowed as parent page types
    subpage_types = ['check.InfoPage']

    # add the get_context method:
    def get_context(self, request):
        # Update context to include only published posts, ordered by reverse-chron
        context = super().get_context(request)
        InfoPages = self.get_children().live().order_by('-first_published_at')
        context['InfoPages'] = InfoPages
        return context

    def events(self):
        # Get the list of live event pages that are descendants of this page
        events = InfoPage.objects.live().descendant_of(self)
        # Filter events list to get ones that are either
        # running now or start in the future
        events = events.filter(date__gte=date.today())
        # Order by date
        events = events.order_by('date')
        return events

    @path('past/')
    def past_posts(self, request):
        """
        View function for the past posts page
        """
        events = InfoPage.objects.live().filter(date__lt=datetime.date.today())
        # NOTE: We are overriding the template here, as well as few context values
        return self.render(
            request,
            context_overrides={
                'title': "Past posts",
                'posts': posts,
            },
            template="events/post_index_historical.html",
        )
    
    # Multiple routes!
    @path('year/<int:year>/')
    @path('year/current/')
    def posts_for_year(self, request, year=None):
        """
        View function for the posts for year page
        """
        if year is None:
            year = datetime.date.today().year
        events = InfoPage.objects.live().filter(date__year=year)
        return self.render(request, context_overrides={
            'title': "Posts for %d" % year,
            'posts': posts,
        })
    
    @re_path(r'^year/(\d+)/count/$')
    def count_for_year(self, request, year=None):
        """
        View function that returns a simple JSON response that
        includes the number of posts scheduled for a specific year
        """
        posts = InfoPage.objects.live().filter(date__year=year)
        # NOTE: The usual template/context rendering process is irrelevant
        # here, so we'll just return a HttpResponse directly
        return JsonResponse({'count': posts.count()})

class InfoPageTag(TaggedItemBase):
    content_object = ParentalKey(
        'InfoPage',
        related_name='tagged_items',
        on_delete=models.CASCADE
    )

class InfoTagIndexPage(Page):
    
    def get_context(self, request):
        # Filter by tag
        tag = request.GET.get('tag')
        InfoPages = InfoPage.objects.filter(tags__name=tag)
        
        # Update template context
        context = super().get_context(request)
        context['InfoPages'] = InfoPages
        return context

class InfoPage(Page):
    allowed_http_methods = [HTTPMethod.GET, HTTPMethod.OPTIONS]
    date = models.DateField("Post date")
    intro = models.CharField(max_length=250)
    body = RichTextField(blank=True)
    authors = ParentalManyToManyField('check.Author', blank=True)

    def __str__(self):
        return f"{self.intro}"

    def get_absolute_url(self):
        return self.intro

    @property
    def preview_sizes(self):
        return [
            {
                "name": "mobile",
                "icon": "mobile-icon",
                "device_width": 320,
                "label": "Preview in mobile size"
            },
            {
                "name": "laptop",
                "icon": "laptop-icon",
                "device_width": 720,
                "label": "Preview on laptop screen size"
            },
            # Add more preview size dictionaries as needed.
        ]
    
    document = models.ForeignKey(
        get_document_model(),
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
    )
        
    search_fields = Page.search_fields + [
        index.SearchField('intro'),
        index.SearchField('body'),
        index.SearchField('authors'),
        index.FilterField('date'),
    ]

    tags = ClusterTaggableManager(through=InfoPageTag, blank=True)
                                  
    def main_image(self):
        gallery_item = self.gallery_images.first()
        
        if gallery_item:
            return gallery_item.image
        else:
            return None
    
    content_panels = Page.content_panels + [
        InlinePanel('related_links', heading="Related links", label="Related link"),
        FieldPanel('document'),
        MultiFieldPanel([
            "date",
            FieldPanel("authors", widget=forms.CheckboxSelectMultiple),
            "tags",       
        ], heading="Blog information"),
        "intro", "body", "gallery_images"
    ]

    promote_panels = [
        MultiFieldPanel(Page.promote_panels, "Common page configuration"),
        FieldPanel('intro'),
    ]

    # Parent page / subpage type rules
    parent_page_types = ['check.InfoIndexPage']
    subpage_types = []

    sidebar_content_panels = [
        FieldPanel('advert'),
        InlinePanel('intro', heading="Intro", label="Intro"),
    ]

    # e.g for Breadcrumbs and stuff
    def event_index(self):
        # Find the closest ancestor which is an event index
        return self.get_ancestors().type(InfoIndexPage).last()

class InfoPageRelatedLink(Orderable):
    page = ParentalKey(InfoPage, on_delete=models.CASCADE, related_name='related_links')
    name = models.CharField(max_length=255)
    url = models.URLField()
    panels = [
        FieldPanel('name'),
        FieldPanel('url'),
    ]    

class InfoPageGalleryImage(Orderable):
    page = ParentalKey(InfoPage, on_delete=models.CASCADE, related_name='gallery_images')
    image = models.ForeignKey(
        'wagtailimages.Image', on_delete=models.CASCADE, related_name='+'
    )
    caption = models.CharField(blank=True, max_length=250)
    panels = ["image", "caption"]
