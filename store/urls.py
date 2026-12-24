from django.urls import path
from . import views, api_views

urlpatterns = [
path('', views.store, name ='store' ),
path('cart/' , views.cart, name = 'cart'),
path('aboutus/' , views.aboutus, name = 'aboutus'),
path('checkout/' , views.checkout, name = 'checkout'),
path('products/' , views.products, name = 'products'),
path('orders/', views.orders, name='orders'),
#
# path('update_item/', views.updateItem, name="update_item"),
# path('process_order/', views.processOrder, name="process_order"),
]

# Django REST Framework API routes
urlpatterns += [
    path('api/products/', api_views.product_list, name='api-products'),
    path('api/products/<int:pk>/', api_views.product_detail, name='api-product-detail'),
    path('api/cart/', api_views.cart, name='api-cart'),
    path('api/update-item/', api_views.update_item, name='api-update-item'),
    path('api/process-order/', api_views.process_order, name='api-process-order'),
    path('api/orders/', api_views.order_list, name='api-orders'),
    path('api/orders/<str:transaction_id>/', api_views.order_detail, name='api-order-detail'),
]
