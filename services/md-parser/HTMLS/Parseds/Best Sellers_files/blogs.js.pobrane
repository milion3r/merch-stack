$('#search-blog').autocomplete({
    source: function(request, response) {
        $.ajax({
            url: `${ $('meta[name=url]').attr('content') }/blog/search`,
            dataType: "json",
            data: {
                q: request.term
            },
            success: function(data) {
                response(data);
            }
        });
    },
    minLength: 3,
    select: function(event, ui) {
        location.href = `${ $('meta[name=url]').attr('content') }/blog/${ ui.item.value }`
    },
    open: function() {
        $(this).removeClass("ui-corner-all").addClass("ui-corner-top");
    },
    close: function() {
        $(this).removeClass("ui-corner-top").addClass("ui-corner-all");
    }
});