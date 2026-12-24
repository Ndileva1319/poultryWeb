from django.contrib import admin

from .models import Customer, Order, OrderItem, Product, ShippingAddress


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    list_display = ('name', 'price', 'stock', 'in_stock')
    list_editable = ('stock',)
    search_fields = ('name',)


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    list_display = ('transaction_id', 'customer', 'complete', 'status', 'date_ordered')
    list_editable = ('status',)
    list_filter = ('status', 'complete')
    search_fields = ('transaction_id', 'customer__name', 'customer__email')


admin.site.register(Customer)
admin.site.register(OrderItem)
admin.site.register(ShippingAddress)
